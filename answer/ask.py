"""Ask a question from the command line. Falls back from Groq to Gemini if Groq is rate-limited.

    python -m answer.ask "How did TCS's operating margin change from FY24 to FY25?"
    python -m answer.ask --sources "..."     # also list the retrieved passages
"""
import argparse
import logging
import sys

from answer.generate import Answerer


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--sources", action="store_true", help="list the retrieved passages")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    sys.stdout.reconfigure(encoding="utf-8")  # the Windows console default (cp1252) can't print ₹

    result = Answerer().answer(args.question)
    print(result["answer"])
    if result["citations"]:
        print("\nCitations (open the PDF at the given PDF page):")
        for c in result["citations"]:
            print(f"  {c['label']}  -> PDF page {c['pdf_page']}")
    if result.get("invalid_markers"):
        print(f"\n(dropped markers that named no source: {', '.join(result['invalid_markers'])})")
    if args.sources:
        print("\nRetrieved:")
        for n, s in enumerate(result["sources"], start=1):
            print(f"  S{n} {s['company']} {s['fiscal_year']} PDF p.{s['pdf_page']} "
                  f"(score {s['score']:.2f}) {s['section'][:60]}")
    where = f"{result['provider']} {result['model']}" + (" (cached)" if result["cached"] else "")
    print(f"\n[{where if result['provider'] else 'no LLM call'}; retrieval {result['retrieval_s']} s"
          + (f", LLM {result['llm_s']} s" if result.get("llm_s") is not None else "") + "]")


if __name__ == "__main__":
    main()
