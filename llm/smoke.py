"""Smoke test against the real APIs: one short prompt per provider (a few hundred tokens).

The reply is cached, so running this again costs nothing; --fresh skips the cache (one real
request per provider).

    python -m llm.smoke
    python -m llm.smoke --providers gemini --fresh
"""
import argparse
import json

from llm.client import CACHE_DIR, LLM, LLMError

PROMPT = [{"role": "system", "content": "Reply with JSON only."},
          {"role": "user", "content": 'Return {"ok": true, "sum": <2+3>}.'}]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--providers", nargs="+", default=["groq", "gemini"])
    parser.add_argument("--fresh", action="store_true", help="skip the cache")
    args = parser.parse_args()
    for name in args.providers:
        llm = LLM(providers=(name,), cache_dir=None if args.fresh else CACHE_DIR)
        try:
            reply = llm.complete(PROMPT, json_mode=True, max_tokens=256)
        except LLMError as error:
            print(f"{name}: FAILED {error}")
            continue
        try:
            ok = json.loads(reply.text).get("sum") == 5
        except (json.JSONDecodeError, AttributeError):
            ok = False
        print(f"{name} ({reply.model}): {'OK' if ok else 'UNEXPECTED'} {reply.text!r} "
              f"cached={reply.cached} {reply.seconds} s usage={reply.usage}")


if __name__ == "__main__":
    main()
