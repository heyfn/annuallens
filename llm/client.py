"""One LLM interface over free tiers: Groq (main) and Gemini (fallback), with a disk cache.

    llm = LLM()                          # Groq, then Gemini if Groq is rate-limited
    llm = LLM(providers=("groq",))       # one provider only (reported eval runs)
    reply = llm.complete([{"role": "system", "content": ...}, {"role": "user", "content": ...}],
                         json_mode=True)
    reply.text, reply.provider, reply.model, reply.cached, reply.usage

Rate limits and errors, per provider:
  429 with a short wait (<= max_wait s)  sleep for it, then retry the same provider
  429 with a long wait (a daily quota)   go to the next provider
  5xx, timeout, connection error         backoff 5, 10 s (+ jitter), then the next provider
                                         (few retries: Gemini counts failed requests
                                         against its 20 a day)
  any other 4xx                          raise LLMError at once (retrying wastes quota)
When no provider is left after rate limits, RateLimitExhausted is raised, so an eval run
stops cleanly and resumes from the cache later.

Keys come from .env (GROQ_API_KEY, GEMINI_API_KEY) or the environment. They are sent only
in headers, never in URLs, and never appear in errors or logs.
"""
import hashlib
import json
import logging
import os
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "cache" / "llm"
CACHE_VERSION = 1  # bump when the request format changes, so old entries are not reused

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Provider:
    name: str     # what callers pass in `providers`
    api: str      # "groq" or "gemini": which request format and URL
    model: str
    key_env: str


PROVIDERS = {
    "groq": Provider("groq", "groq", "openai/gpt-oss-120b", "GROQ_API_KEY"),
    "gemini": Provider("gemini", "gemini", "gemini-3.8-flash", "GEMINI_API_KEY"),
    # The eval's text grader: a different model family from the answerer, and Groq's quotas
    # are per model, so grading doesn't spend the answerer's 100 requests a day.
    "qwen": Provider("qwen", "groq", "qwen/qwen3.8-27b", "GROQ_API_KEY"),
}

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(Exception):
    """A request the provider refused (bad request, auth, ...): retrying would not help."""


class RateLimitExhausted(LLMError):
    """Every provider is rate-limited for longer than max_wait (e.g. the daily quota is spent)."""

    def __init__(self, message: str, retry_after: float | None):
        super().__init__(message)
        self.retry_after = retry_after


class _RateLimited(Exception):
    def __init__(self, retry_after: float | None, daily: bool):
        self.retry_after, self.daily = retry_after, daily


class _Transient(Exception):
    pass


@dataclass
class Reply:
    text: str
    provider: str
    model: str
    cached: bool = False
    usage: dict = field(default_factory=dict)
    seconds: float = 0.0


def _duration(text: str) -> float | None:
    """'34s', '1.5s', '2m30s', '14m24s', '667ms' -> seconds."""
    match = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?"
                         r"(?:(\d+(?:\.\d+)?)ms)?", text.strip())
    if not match or not any(match.groups()):
        return None
    h, m, s, ms = (float(g) if g else 0.0 for g in match.groups())
    return h * 3600 + m * 60 + s + ms / 1000


def parse_rate_limit(response: httpx.Response) -> _RateLimited:
    """How long a 429 says to wait, and whether it is a daily quota.
    Groq sends `retry-after` in seconds; Gemini puts `retryDelay` and a quota id naming the
    period ("...PerDay...") in the JSON body."""
    retry_after = None
    header = response.headers.get("retry-after")
    if header:
        try:
            retry_after = float(header)
        except ValueError:
            pass
    body = response.text
    if retry_after is None:
        match = re.search(r'"retryDelay"\s*:\s*"([^"]+)"', body)
        if match:
            retry_after = _duration(match.group(1))
    daily = bool(re.search(r"per ?day|requests per day|\bRPD\b|tokens per day|\bTPD\b", body, re.I))
    return _RateLimited(retry_after, daily)


def _redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text


class LLM:
    def __init__(self, providers: tuple[str, ...] = ("groq", "gemini"), cache_dir: Path | None = CACHE_DIR,
                 transport: httpx.BaseTransport | None = None, env: dict | None = None,
                 sleep=time.sleep, max_wait: float = 30.0, retries: int = 2, timeout: float = 180.0):
        """cache_dir=None turns the cache off. `transport`, `env` and `sleep` are for tests."""
        unknown = [p for p in providers if p not in PROVIDERS]
        if unknown or not providers:
            raise ValueError(f"providers must be from {list(PROVIDERS)}, got {providers!r}")
        self.providers = [PROVIDERS[p] for p in providers]
        self.cache_dir = cache_dir
        if env is None:
            env = {**dotenv_values(ROOT / ".env"), **os.environ}
        self._keys = {p.name: env.get(p.key_env) for p in self.providers}
        self._http = httpx.Client(transport=transport, timeout=timeout)
        self._sleep, self.max_wait, self.retries = sleep, max_wait, retries
        self._tokens_left: dict[str, tuple[int, float]] = {}  # provider -> (tokens, monotonic reset)

    # ---------- public ----------
    def complete(self, messages: list[dict], *, temperature: float = 0.0, max_tokens: int = 2048,
                 json_mode: bool = False) -> Reply:
        request = {"messages": messages, "temperature": temperature, "max_tokens": max_tokens,
                   "json_mode": json_mode}
        key = self._cache_key(request)
        cached = self._cache_get(key)
        if cached is not None:
            return Reply(**cached, cached=True)

        last_limit: _RateLimited | None = None
        for i, provider in enumerate(self.providers):
            nxt = self.providers[i + 1].name if i + 1 < len(self.providers) else None
            try:
                started = time.perf_counter()
                text, usage = self._call_with_retries(provider, request)
            except _RateLimited as limit:
                last_limit = limit
                log.warning("%s rate-limited (%s)%s", provider.name,
                            "daily quota" if limit.daily else f"retry after {limit.retry_after} s",
                            f"; falling back to {nxt}" if nxt else "")
                continue
            except _Transient as error:
                if nxt is None:
                    raise LLMError(f"{provider.name}: {error}") from None
                log.warning("%s failing (%s); falling back to %s", provider.name, error, nxt)
                continue
            reply = Reply(text=text, provider=provider.name, model=provider.model, usage=usage,
                          seconds=round(time.perf_counter() - started, 2))
            self._cache_put(key, request, reply)
            return reply
        raise RateLimitExhausted(
            f"all providers rate-limited ({', '.join(p.name for p in self.providers)})",
            last_limit.retry_after if last_limit else None)

    # ---------- one provider ----------
    def _call_with_retries(self, provider: Provider, request: dict) -> tuple[str, dict]:
        api_key = self._keys.get(provider.name)
        if not api_key:
            raise LLMError(f"{provider.key_env} is not set (in .env or the environment)")
        for attempt in range(self.retries + 1):
            try:
                return self._call(provider, api_key, request)
            except _RateLimited as limit:
                long_wait = limit.daily or limit.retry_after is None or limit.retry_after > self.max_wait
                if long_wait or attempt == self.retries:
                    raise
                self._sleep(limit.retry_after + random.uniform(0, 0.5))
            except _Transient:
                if attempt == self.retries:
                    raise
                # Gemini's free tier answers 503 "high demand" for tens of seconds at a time
                self._sleep(min(60, 5 * 2 ** attempt) + random.uniform(0, 1))
        raise AssertionError("unreachable")

    def _call(self, provider: Provider, api_key: str, request: dict) -> tuple[str, dict]:
        if provider.api == "groq":
            url, headers, body = GROQ_URL, {"Authorization": f"Bearer {api_key}"}, self._groq_body(provider, request)
        else:
            url = GEMINI_URL.format(model=provider.model)
            headers, body = {"x-goog-api-key": api_key}, self._gemini_body(request)
        self._pace(provider, body)
        try:
            response = self._http.post(url, headers=headers, json=body)
        except (httpx.TimeoutException, httpx.TransportError) as error:
            raise _Transient(type(error).__name__) from None
        if response.status_code == 429:
            raise parse_rate_limit(response)
        if response.status_code >= 500:
            raise _Transient(f"HTTP {response.status_code}")
        if response.status_code != 200:
            detail = _redact(response.text[:500], [api_key])
            raise LLMError(f"{provider.name} HTTP {response.status_code}: {detail}")
        self._note_tokens_left(provider, response)
        data = response.json()
        return self._groq_text(data) if provider.api == "groq" else self._gemini_text(data)

    # ---------- pacing (Groq: 8,000 tokens a minute) ----------
    def _note_tokens_left(self, provider: Provider, response: httpx.Response) -> None:
        left, reset = (response.headers.get("x-ratelimit-remaining-tokens"),
                       response.headers.get("x-ratelimit-reset-tokens"))
        seconds = _duration(reset) if reset else None
        if left is not None and seconds is not None:
            self._tokens_left[provider.name] = (int(left), time.monotonic() + seconds)

    def _pace(self, provider: Provider, body: dict) -> None:
        """Wait for the token window to refill before a request that would not fit in it,
        instead of sending it and collecting a 429. The estimate is generous: ~3 characters
        per token of the request, plus room for the reply."""
        if provider.name not in self._tokens_left:
            return
        left, reset_at = self._tokens_left[provider.name]
        estimate = len(json.dumps(body, ensure_ascii=False)) // 3 + 500
        wait = reset_at - time.monotonic()
        if estimate > left and wait > 0:
            log.info("%s: waiting %.1f s for the token window (%d left, ~%d needed)",
                     provider.name, wait, left, estimate)
            self._sleep(min(wait, 65.0) + 0.5)

    @staticmethod
    def _groq_body(provider: Provider, request: dict) -> dict:
        body = {"model": provider.model, "messages": request["messages"],
                "temperature": request["temperature"], "max_tokens": request["max_tokens"]}
        if provider.model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"  # hidden reasoning tokens count against 8k TPM
        if request["json_mode"]:
            body["response_format"] = {"type": "json_object"}
        return body

    @staticmethod
    def _groq_text(data: dict) -> tuple[str, dict]:
        usage = data.get("usage") or {}
        text = data["choices"][0]["message"].get("content") or ""
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()  # Qwen-style reasoning
        return (text,
                {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens")})

    @staticmethod
    def _gemini_body(request: dict) -> dict:
        system = [m["content"] for m in request["messages"] if m["role"] == "system"]
        contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                    for m in request["messages"] if m["role"] != "system"]
        config = {"temperature": request["temperature"], "maxOutputTokens": request["max_tokens"],
                  "thinkingConfig": {"thinkingLevel": "low"}}  # thinking took 36-46 s for "Say OK"
        if request["json_mode"]:
            config["responseMimeType"] = "application/json"
        body = {"contents": contents, "generationConfig": config}
        if system:
            body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
        return body

    @staticmethod
    def _gemini_text(data: dict) -> tuple[str, dict]:
        candidates = data.get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text and candidates:
            raise LLMError(f"gemini returned no text (finishReason {candidates[0].get('finishReason')})")
        usage = data.get("usageMetadata") or {}
        return text, {"prompt_tokens": usage.get("promptTokenCount"),
                      "completion_tokens": usage.get("candidatesTokenCount"),
                      "thinking_tokens": usage.get("thoughtsTokenCount")}

    # ---------- cache ----------
    def _cache_key(self, request: dict) -> str:
        """The provider chain is part of the key, not the provider that answered: otherwise a
        fallback answer would be stored under Gemini's key, and every re-run would try Groq
        first, miss, and spend a request."""
        chain = [f"{p.name}:{p.model}" for p in self.providers]
        blob = json.dumps({"v": CACHE_VERSION, "chain": chain, **request}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _cache_get(self, key: str) -> dict | None:
        if self.cache_dir is None:
            return None
        path = self.cache_dir / f"{key}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))["reply"]

    def _cache_put(self, key: str, request: dict, reply: Reply) -> None:
        if self.cache_dir is None:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        entry = {"request": request, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "reply": {"text": reply.text, "provider": reply.provider, "model": reply.model,
                           "usage": reply.usage, "seconds": reply.seconds}}
        tmp = self.cache_dir / f"{key}.json.tmp"
        tmp.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.cache_dir / f"{key}.json")  # a final name only ever holds a whole entry
