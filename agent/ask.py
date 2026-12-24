"""Ask the agent from the command line and see its steps. Falls back from Groq to Gemini.

    python -m agent.ask "By what percentage did Wipro's consolidated basic EPS change from FY24 to FY25?"
    python -m agent.ask --quiet "..."      # answer and citations only
    python -m agent.ask --provider groq "..."  # Groq only: the same cache entries as the eval
"""
import argparse
import logging
import sys

from agent.agent import Agent
from llm.client import LLM


def show_step(step: dict) -> None:
    kind = step["step"]
    if "error" in step and kind != "calculate":
        print(f"  [{kind}] ERROR {step['error']}")
    elif kind == "plan":
        print(f"  [plan] answerable={step['answerable']}")
        for v in step["variables"]:
            print(f"    var {v['name']}: {v.get('metric')} | {v.get('company')} {v.get('period')}"
                  f" | basis {v.get('basis')} | query: {v.get('query')}")
        for c in step["calculations"]:
            print(f"    calc {c.get('name')} = {c['expression']}  -> {c.get('unit')}")
        if step.get("final"):
            print(f"    headline: {step['final']}")
    elif kind == "retrieve":
        print(f"  [retrieve] {step['company']} {step['fiscal_year']}: \"{step['query']}\" -> PDF pages {step['pages']}")
    elif kind == "get_table":
        print(f"  [get_table] {step['table_id']} -> PDF pages {step['pages']}")
    elif kind in ("extract", "retry extract"):
        print(f"  [{kind}] {step['passages']} passages")
        for c in step["candidates"]:
            print(f"    {c.get('name')} = {c.get('value')} {c.get('unit') or ''} ({c.get('basis')}, S{c.get('source')})")
        for m in step["missing"]:
            print(f"    missing {m.get('name')}: query={m.get('query')} table_id={m.get('table_id')}")
    elif kind == "resolve":
        for name, v in step["values"].items():
            print(f"  [resolve] {name} = {v['value']} {v.get('unit') or ''} from the {v['report']} report (S{v['source']})")
            for note in v["notes"]:
                print(f"    note: {note}")
        if step["missing"]:
            print(f"  [resolve] still missing: {', '.join(step['missing'])}")
    elif kind == "calculate":
        if "error" in step:
            print(f"  [calculate] {step.get('name')} = {step['expression']}  ERROR {step['error']}")
        else:
            inputs = ", ".join(f"{n}={i['value']} {i['unit'] or ''}".strip() for n, i in step["inputs"].items())
            print(f"  [calculate] {step.get('name')} = {step['expression']} with {inputs} -> {step['value']:.6g} {step['unit'] or ''}")
    elif kind == "compose":
        print("  [compose] answer written from the values above")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--quiet", action="store_true", help="answer and citations only")
    parser.add_argument("--provider", help="use only this provider, no fallback (shares the eval's cache)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    sys.stdout.reconfigure(encoding="utf-8")

    llm = LLM(providers=(args.provider,)) if args.provider else LLM()
    result = Agent(llm=llm).answer(args.question)
    if not args.quiet:
        print("Steps:")
        for step in result["steps"]:
            show_step(step)
        print()
    print(result["answer"])
    if result["citations"]:
        print("\nCitations (open the PDF at the given PDF page):")
        for c in result["citations"]:
            print(f"  {c['label']}  -> PDF page {c['pdf_page']}")
    if result.get("reason"):
        print(f"\n({result['reason']})")
    where = f"{result['provider']} {result['model']}" + (" (cached)" if result["cached"] else "")
    print(f"\n[{result['llm_calls']} LLM calls, {where if result['provider'] else 'no LLM'}; "
          f"retrieval {result['retrieval_s']} s, LLM {result['llm_s']} s]")


if __name__ == "__main__":
    main()
