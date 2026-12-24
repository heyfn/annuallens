"""LLM client: providers, retries, fallback and cache, against a fake HTTP transport."""
import json

import httpx
import pytest

from llm.client import LLM, LLMError, RateLimitExhausted, parse_rate_limit

ENV = {"GROQ_API_KEY": "gsk-secret-groq", "GEMINI_API_KEY": "secret-gemini"}
MESSAGES = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}]


def groq_ok(text="hello"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}],
                                     "usage": {"prompt_tokens": 5, "completion_tokens": 1}})


def gemini_ok(text="hola"):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [
        {"text": "thinking...", "thought": True}, {"text": text}]}}],
        "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1}})


def make(responses, tmp_path=None, **kwargs):
    """An LLM whose HTTP calls are answered from `responses` (provider name -> list)."""
    calls, sleeps = [], []

    def handler(request: httpx.Request):
        name = "groq" if "groq" in request.url.host else "gemini"
        calls.append((name, request))
        return responses[name].pop(0)

    llm = LLM(transport=httpx.MockTransport(handler), env=ENV, sleep=sleeps.append,
              cache_dir=tmp_path, **kwargs)
    return llm, calls, sleeps


def test_groq_request_and_reply(tmp_path):
    llm, calls, _ = make({"groq": [groq_ok()]}, tmp_path)
    reply = llm.complete(MESSAGES, json_mode=True)
    assert (reply.text, reply.provider, reply.cached) == ("hello", "groq", False)
    body = json.loads(calls[0][1].content)
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning_effort"] == "low"
    assert calls[0][1].headers["authorization"] == "Bearer gsk-secret-groq"


def test_cache_hit_makes_no_request(tmp_path):
    llm, calls, _ = make({"groq": [groq_ok()]}, tmp_path)
    llm.complete(MESSAGES)
    again = llm.complete(MESSAGES)
    assert again.cached and again.text == "hello" and len(calls) == 1
    other, _, _ = make({"groq": [groq_ok("different")]}, tmp_path)
    assert other.complete(MESSAGES, max_tokens=99).text == "different"  # other params: new key


def test_short_429_is_retried_on_same_provider(tmp_path):
    llm, calls, sleeps = make({"groq": [httpx.Response(429, headers={"retry-after": "2"}), groq_ok()]}, tmp_path)
    assert llm.complete(MESSAGES).provider == "groq"
    assert [c[0] for c in calls] == ["groq", "groq"]
    assert 2 <= sleeps[0] < 2.6


def test_daily_429_falls_back_to_gemini(tmp_path):
    daily = httpx.Response(429, headers={"retry-after": "3600"},
                           text='{"error": {"message": "Rate limit reached on requests per day (RPD)"}}')
    llm, calls, sleeps = make({"groq": [daily], "gemini": [gemini_ok()]}, tmp_path)
    reply = llm.complete(MESSAGES)
    assert (reply.provider, reply.text) == ("gemini", "hola")  # thought parts left out
    assert sleeps == []
    gemini_body = json.loads(calls[1][1].content)
    assert gemini_body["systemInstruction"]["parts"][0]["text"] == "Be brief."
    assert calls[1][1].headers["x-goog-api-key"] == "secret-gemini"
    assert "secret" not in str(calls[1][1].url)


def test_cached_fallback_answer_is_reused_without_trying_groq(tmp_path):
    daily = httpx.Response(429, headers={"retry-after": "3600"})
    llm, calls, _ = make({"groq": [daily], "gemini": [gemini_ok()]}, tmp_path)
    llm.complete(MESSAGES)
    llm2, calls2, _ = make({"groq": [], "gemini": []}, tmp_path)
    assert llm2.complete(MESSAGES).provider == "gemini" and calls2 == []


def test_single_provider_raises_instead_of_falling_back(tmp_path):
    daily = httpx.Response(429, headers={"retry-after": "50000"})
    llm, calls, _ = make({"groq": [daily]}, tmp_path, providers=("groq",))
    with pytest.raises(RateLimitExhausted) as info:
        llm.complete(MESSAGES)
    assert info.value.retry_after == 50000 and len(calls) == 1
    assert not list(tmp_path.glob("*.json"))  # nothing cached


def test_server_errors_back_off_then_fall_back(tmp_path):
    llm, calls, sleeps = make({"groq": [httpx.Response(503)] * 3, "gemini": [gemini_ok()]}, tmp_path, retries=2)
    assert llm.complete(MESSAGES).provider == "gemini"
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]


def test_bad_request_is_not_retried_and_hides_the_key(tmp_path):
    bad = httpx.Response(401, text="invalid key gsk-secret-groq")
    llm, calls, sleeps = make({"groq": [bad]}, tmp_path)
    with pytest.raises(LLMError) as info:
        llm.complete(MESSAGES)
    assert len(calls) == 1 and sleeps == []
    assert "gsk-secret-groq" not in str(info.value)


def test_qwen_grader_goes_to_groq_without_reasoning_effort(tmp_path):
    llm, calls, _ = make({"groq": [groq_ok("<think>hmm</think>PASS")]}, tmp_path, providers=("qwen",))
    reply = llm.complete(MESSAGES)
    assert (reply.text, reply.provider, reply.model) == ("PASS", "qwen", "qwen/qwen3.8-27b")
    assert "reasoning_effort" not in json.loads(calls[0][1].content)


def test_waits_for_the_token_window_before_a_request_that_would_not_fit(tmp_path):
    low = groq_ok()
    low.headers.update({"x-ratelimit-remaining-tokens": "200", "x-ratelimit-reset-tokens": "7.5s"})
    llm, calls, sleeps = make({"groq": [low, groq_ok("second")]}, tmp_path)
    llm.complete(MESSAGES)
    assert sleeps == []
    llm.complete([{"role": "user", "content": "x" * 3000}])  # ~1,500 tokens > 200 left
    assert len(sleeps) == 1 and 7 < sleeps[0] <= 8.1


def test_durations():
    from llm.client import _duration
    assert _duration("667ms") == 0.667 and _duration("14m24s") == 864 and _duration("7.66s") == 7.66


def test_missing_key_names_the_variable_only():
    llm = LLM(providers=("groq",), env={}, cache_dir=None)
    with pytest.raises(LLMError, match="GROQ_API_KEY is not set"):
        llm.complete(MESSAGES)


def test_gemini_429_body_is_parsed():
    body = json.dumps({"error": {"code": 429, "details": [
        {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "34s"}]}})
    limit = parse_rate_limit(httpx.Response(429, text=body))
    assert limit.retry_after == 34 and limit.daily
    minute = parse_rate_limit(httpx.Response(429, text='{"retryDelay": "1m30s", "quotaId": "PerMinute"}'))
    assert minute.retry_after == 90 and not minute.daily
