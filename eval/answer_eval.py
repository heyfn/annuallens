"""Answer-accuracy eval over eval/questions.json.

Scoring:
  numeric answers   correct if the answer's `value` is within 1% of the reference, after
                    converting currency scales (crore / lakh / million / billion). A missing
                    value or a refusal is wrong.
  text answers      graded by an LLM (Groq qwen3.8-27b, a different model family from the
                    answerer) with a fixed rubric; a refusal is wrong without asking.
  not_found         correct only if the system answers "Not found in the reports".
Also reported: false refusals on answerable questions, citation hit (did the answer cite the
source's pdf_page?), whether the source page reached the prompt at all, and latency.

One provider end to end, never a fallback: when its daily quota runs out, the run stops and
writes nothing; run it again the next day and the cache supplies every answer already paid for.

Usage:
    python -m eval.answer_eval                      # Phase 3 answerer -> eval/answer_results.md
    python -m eval.answer_eval --system agent       # Phase 4 agent -> eval/agent_results.md,
                                                    # plus eval/phase4_comparison.md
    python -m eval.answer_eval --system agent --questions eval/heldout.json   # held-out set
    python -m eval.answer_eval --ids q01 q13 q25    # a few questions, no results file
"""
import argparse
import json
import logging
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

from agent.agent import Agent
from agent.calculator import parse_unit
from answer.generate import Answerer
from llm.client import LLM, LLMError, RateLimitExhausted

EVAL_DIR = Path(__file__).resolve().parent
QUESTIONS = EVAL_DIR / "questions.json"
TOLERANCE = 0.01
GRADER = "qwen"
TYPES = ["lookup", "calculation", "cross_year", "cross_company", "not_found"]

SCALES = {"crore": 1e7, "cr": 1e7, "lakh": 1e5, "lac": 1e5, "million": 1e6, "mn": 1e6,
          "billion": 1e9, "bn": 1e9, "thousand": 1e3}

GRADER_PROMPT = """You grade answers to questions about company annual reports against a reference answer.

Rubric (apply exactly):
- CORRECT if the candidate states every key fact in the reference: the same names, the same ranking order or winner, and the same figures (allowing rounding differences within 1% and different but equivalent number formats or units, e.g. 2,55,324 crore = 255,324 crore).
- Extra correct detail is fine. Ignore citation brackets like [TCS FY25, p. 179].
- INCORRECT if any key fact is missing, different or contradicted, if the order or winner differs, or if the candidate says the information was not found.

Return JSON: {"verdict": "correct" or "incorrect", "reason": "<one sentence>"}"""


def scale(unit: str | None) -> float | None:
    for word in re.findall(r"[a-z]+", (unit or "").lower()):
        if word in SCALES:
            return SCALES[word]
    return None


def numeric_correct(expected: float, expected_unit: str, value, unit: str | None) -> tuple[bool, str]:
    if value is None:
        return False, "no value given"
    value = float(value)
    want_currency, want = parse_unit(expected_unit)
    got_currency, got = parse_unit(unit)
    if want_currency and want_currency == got_currency and want != got:
        value = value * got / want  # e.g. 4,199,550 INR (per employee) = 42.0 INR lakh
    else:
        want, got = scale(expected_unit), scale(unit)
        if want and got and want != got:
            value = value * got / want
    if expected == 0:
        ok = abs(value) < 1e-9
    else:
        ok = abs(value - expected) <= TOLERANCE * abs(expected)
    return ok, f"got {value:g} vs {expected:g}"


def grade_text(grader: LLM, question: dict, answer: str) -> tuple[bool, str]:
    messages = [{"role": "system", "content": GRADER_PROMPT},
                {"role": "user", "content": f"Question: {question['question']}\n"
                                            f"Reference answer: {question['answer']}\n"
                                            f"Candidate answer: {answer}"}]
    reply = grader.complete(messages, json_mode=True, max_tokens=300)
    try:
        data = json.loads(reply.text)
    except json.JSONDecodeError:
        return False, f"grader reply not JSON: {reply.text[:100]!r}"
    return data.get("verdict") == "correct", f"grader: {data.get('reason', '')}"


def grade(question: dict, result: dict, grader: LLM) -> dict:
    if question["type"] == "not_found":
        ok = result["not_found"]
        return {"correct": ok, "why": "refused" if ok else "answered instead of refusing"}
    if result["not_found"]:
        return {"correct": False, "why": "false refusal: " + result.get("reason", "")}
    if isinstance(question["answer"], (int, float)):
        ok, why = numeric_correct(question["answer"], question["unit"], result["value"], result["unit"])
    else:
        ok, why = grade_text(grader, question, result["answer"])
    return {"correct": ok, "why": why}


def source_hits(question: dict, result: dict) -> dict:
    """Share of the question's source pages that were cited, and that reached the prompt."""
    keys = [(s["company"], s["fiscal_year"], s["pdf_page"]) for s in question["sources"]]
    if not keys:
        return {"cited": None, "in_prompt": None}
    cited = {(c["company"], c["fiscal_year"], c["pdf_page"]) for c in result["citations"]}
    prompt = {(s["company"], s["fiscal_year"], s["pdf_page"]) for s in result["sources"]}
    return {"cited": sum(k in cited for k in keys) / len(keys),
            "in_prompt": sum(k in prompt for k in keys) / len(keys)}


SYSTEMS = {
    "answer": ("Phase 3 answerer: one filtered lookup per report the question names, hybrid + MiniLM "
               "reranker, 12 passages at most, one LLM call, arithmetic by the LLM."),
    "agent": ("Phase 4 agent: LLM plan, one lookup per variable and report (hybrid + MiniLM + BM25 top 1), "
              "values extracted and checked against their passages, basis and restated rules and all "
              "arithmetic in code, answer composed from the computed values."),
}


def build(system: str, provider: str):
    """The system under test and a function that warms up its models."""
    llm = LLM(providers=(provider,))
    if system == "agent":
        agent = Agent(llm=llm)
        return agent, lambda: agent.tools.retrieve("warm up", "TCS", "FY25")
    answerer = Answerer(llm=llm)
    return answerer, lambda: answerer.retriever.retrieve("warm up", {"company": "TCS", "fiscal_year": "FY25"})


def failed(question: str, error: Exception) -> dict:
    """A question whose LLM call failed for a reason other than the quota (e.g. invalid JSON)."""
    return {"question": question, "answer": "Not found in the reports", "value": None, "unit": None,
            "not_found": True, "citations": [], "invalid_markers": [], "uncited": False, "sources": [],
            "retrieval_s": 0.0, "llm_s": None, "provider": None, "model": None, "cached": None,
            "reason": f"LLM error: {error}"}


def run(questions: list[dict], provider: str, system: str = "answer") -> list[dict]:
    target, warm_up = build(system, provider)
    grader = LLM(providers=(GRADER,))
    warm_up()  # load models outside the timing
    rows = []
    for i, q in enumerate(questions, start=1):
        started = time.perf_counter()
        try:
            result = target.answer(q["question"])
        except RateLimitExhausted:
            raise
        except LLMError as error:
            result = failed(q["question"], error)
        result.setdefault("llm_calls", 1 if result.get("provider") else 0)
        row = {"id": q["id"], "type": q["type"], "question": q["question"], "expected": q["answer"],
               "expected_unit": q["unit"], **result, **grade(q, result, grader), **source_hits(q, result),
               "wall_s": round(time.perf_counter() - started, 2)}
        rows.append(row)
        print(f"[{i}/{len(questions)}] {q['id']} {'OK ' if row['correct'] else 'BAD'} "
              f"{row['why'][:90]}  ({row['provider'] or 'no LLM'}{', cached' if row['cached'] else ''})",
              flush=True)
    return rows


def pct(x: float) -> str:
    return f"{x:.0%}"


def report(rows: list[dict], provider_model: str, system: str = "answer") -> str:
    answerable = [r for r in rows if r["type"] != "not_found"]
    not_found = [r for r in rows if r["type"] == "not_found"]
    numeric = [r for r in answerable if isinstance(r["expected"], (int, float))]
    text = [r for r in answerable if not isinstance(r["expected"], (int, float))]
    cited = [r["cited"] for r in answerable if r["cited"] is not None]
    in_prompt = [r["in_prompt"] for r in answerable if r["in_prompt"] is not None]
    fresh = [r["retrieval_s"] + (r.get("llm_s") or 0) for r in rows]
    n_correct = sum(r["correct"] for r in rows)

    lines = [f"# Answer eval ({len(rows)} questions)", "",
             f"{SYSTEMS[system]} LLM: {provider_model}, temperature 0, one provider for the whole run. "
             "Numeric answers correct within 1%; text answers graded by Groq qwen3.8-27b with a fixed rubric; not-found "
             f"questions correct only when refused. With {len(rows)} questions one question is "
             f"{100 / len(rows):.1f} points.", "",
             "| Metric | Result |", "|---|---|",
             f"| **Overall accuracy** | **{n_correct}/{len(rows)} ({pct(n_correct / len(rows))})** |",
             f"| Numeric answers within 1% | {sum(r['correct'] for r in numeric)}/{len(numeric)} |",
             f"| Text answers (LLM-graded) | {sum(r['correct'] for r in text)}/{len(text)} |",
             f"| Not-found questions refused | {sum(r['correct'] for r in not_found)}/{len(not_found)} |",
             f"| False refusals (answerable questions refused) | "
             f"{sum(r['not_found'] for r in answerable)}/{len(answerable)} |",
             f"| Source page cited in the answer | {pct(statistics.mean(cited))} of sources |",
             f"| Source page in the prompt (retrieval) | {pct(statistics.mean(in_prompt))} of sources |",
             f"| Answers with no citation | {sum(r['uncited'] for r in answerable)} |",
             f"| Markers naming no source (dropped) | {sum(len(r['invalid_markers']) for r in rows)} |",
             f"| Median latency (retrieval + LLM) | {statistics.median(fresh):.1f} s |",
             f"| Median retrieval / LLM time | {statistics.median(r['retrieval_s'] for r in rows):.1f} s / "
             f"{statistics.median(r['llm_s'] for r in rows if r.get('llm_s') is not None):.1f} s |",
             f"| LLM requests per question (mean) | {statistics.mean(r['llm_calls'] for r in rows):.1f} |",
             "", "## By question type", "",
             "| Type | Questions | Correct | Source cited | Source in prompt |", "|---|---|---|---|---|"]
    by_type = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r)
    for t in TYPES:
        rs = by_type.get(t, [])
        if not rs:
            continue
        c = [r["cited"] for r in rs if r["cited"] is not None]
        p = [r["in_prompt"] for r in rs if r["in_prompt"] is not None]
        lines.append(f"| {t} | {len(rs)} | {sum(r['correct'] for r in rs)}/{len(rs)} ({pct(sum(r['correct'] for r in rs) / len(rs))}) | "
                     f"{pct(statistics.mean(c)) if c else '-'} | {pct(statistics.mean(p)) if p else '-'} |")
    lines += ["", "## Per question", "",
              "| Question | Correct | Expected | Got | Why | Cited |", "|---|---|---|---|---|---|"]
    for r in rows:
        got = "Not found" if r["not_found"] else (
            f"{r['value']:g} {r['unit'] or ''}".strip() if r["value"] is not None else "(text)")
        cites = "; ".join(c["label"] for c in r["citations"]) or "-"
        why = r["why"].replace("|", "/")[:120]
        expected = f"{r['expected']} {r['expected_unit'] if r['expected_unit'] != 'text' else ''}".strip()
        lines.append(f"| {r['id']} {r['type']} | {'yes' if r['correct'] else 'no'} | {expected.replace('|', '/')} | "
                     f"{got} | {why} | {cites} |")
    return "\n".join(lines) + "\n"


def compare(base: list[dict], agent: list[dict], title: str) -> str:
    """Phase 3 vs Phase 4 on the same questions."""
    def share(rows, keep=lambda r: True):
        rs = [r for r in rows if keep(r)]
        return f"{sum(r['correct'] for r in rs)}/{len(rs)} ({pct(sum(r['correct'] for r in rs) / len(rs))})" if rs else "-"

    def mean_of(rows, key):
        vals = [r[key] for r in rows if r["type"] != "not_found" and r.get(key) is not None]
        return pct(statistics.mean(vals)) if vals else "-"

    def numeric(r):
        return isinstance(r["expected"], (int, float))

    lines = [f"# {title}", "", "Same questions, same grader, same LLM (Groq gpt-oss-120b, temperature 0).", "",
             "| Metric | Phase 3 answerer | Phase 4 agent |", "|---|---|---|",
             f"| **Overall** | **{share(base)}** | **{share(agent)}** |",
             f"| Numeric within 1% | {share(base, lambda r: numeric(r) and r['type'] != 'not_found')} | "
             f"{share(agent, lambda r: numeric(r) and r['type'] != 'not_found')} |",
             f"| Text (LLM-graded) | {share(base, lambda r: not numeric(r) and r['type'] != 'not_found')} | "
             f"{share(agent, lambda r: not numeric(r) and r['type'] != 'not_found')} |",
             f"| Not-found refused | {share(base, lambda r: r['type'] == 'not_found')} | "
             f"{share(agent, lambda r: r['type'] == 'not_found')} |",
             f"| False refusals | {sum(r['not_found'] for r in base if r['type'] != 'not_found')} | "
             f"{sum(r['not_found'] for r in agent if r['type'] != 'not_found')} |",
             f"| Source page in prompt | {mean_of(base, 'in_prompt')} | {mean_of(agent, 'in_prompt')} |",
             f"| Source page cited | {mean_of(base, 'cited')} | {mean_of(agent, 'cited')} |",
             f"| LLM requests per question | {statistics.mean(r['llm_calls'] for r in base):.1f} | "
             f"{statistics.mean(r['llm_calls'] for r in agent):.1f} |",
             f"| Median latency (retrieval + LLM) | "
             f"{statistics.median(r['retrieval_s'] + (r.get('llm_s') or 0) for r in base):.1f} s | "
             f"{statistics.median(r['retrieval_s'] + (r.get('llm_s') or 0) for r in agent):.1f} s |"]
    for t in TYPES:
        lines.append(f"| {t} | {share(base, lambda r: r['type'] == t)} | {share(agent, lambda r: r['type'] == t)} |")
    by_id = {r["id"]: r for r in base}
    changed = [(by_id[r["id"]], r) for r in agent if r["id"] in by_id and by_id[r["id"]]["correct"] != r["correct"]]
    lines += ["", "## Questions whose result changed", "", "| Question | Phase 3 | Phase 4 | Phase 4 why |",
              "|---|---|---|---|"]
    for b, a in changed:
        lines.append(f"| {a['id']} {a['type']} | {'yes' if b['correct'] else 'no'} | {'yes' if a['correct'] else 'no'} | "
                     f"{a['why'].replace('|', '/')[:110]} |")
    return "\n".join(lines) + "\n"


def output_paths(questions_path: Path, system: str) -> tuple[Path, Path]:
    """eval/answer_results.* and eval/agent_results.* for the main set; eval/<set>_<system>_results.*
    for another question file (the held-out set)."""
    stem = f"{system}_results" if questions_path == QUESTIONS else f"{questions_path.stem}_{system}_results"
    return EVAL_DIR / f"{stem}.md", EVAL_DIR / f"{stem}.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--system", choices=list(SYSTEMS), default="answer")
    parser.add_argument("--questions", type=Path, default=QUESTIONS, help="question file (default eval/questions.json)")
    parser.add_argument("--provider", default="groq", help="the one provider for the whole run")
    parser.add_argument("--ids", nargs="+", help="only these questions; no results file is written")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    sys.stdout.reconfigure(encoding="utf-8")

    questions = json.loads(args.questions.read_text(encoding="utf-8"))["questions"]
    if args.ids:
        questions = [q for q in questions if q["id"] in args.ids]
    try:
        rows = run(questions, args.provider, args.system)
    except RateLimitExhausted as error:
        wait = f" (retry in about {error.retry_after / 3600:.1f} h)" if error.retry_after else ""
        print(f"\nSTOPPED: {error}{wait}. Answers so far are cached; run the same command again "
              "after the quota resets and it continues from the cache. No results written.")
        sys.exit(2)
    if args.ids:
        return
    md, js = output_paths(args.questions.resolve(), args.system)
    model = next((r["model"] for r in rows if r["model"]), args.provider)
    md.write_text(report(rows, f"{args.provider} {model}", args.system), encoding="utf-8")
    js.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nWrote {md.name} and {js.name}")

    base_js, agent_js = output_paths(args.questions.resolve(), "answer")[1], output_paths(args.questions.resolve(), "agent")[1]
    if base_js.exists() and agent_js.exists():
        name = "phase4_comparison.md" if args.questions.resolve() == QUESTIONS else f"{args.questions.stem}_comparison.md"
        title = ("Phase 3 vs Phase 4 on eval/questions.json" if name == "phase4_comparison.md"
                 else f"Phase 3 vs Phase 4 on {args.questions.name} (held out: not used during development)")
        (EVAL_DIR / name).write_text(compare(json.loads(base_js.read_text(encoding="utf-8")),
                                             json.loads(agent_js.read_text(encoding="utf-8")), title),
                                     encoding="utf-8")
        print(f"Wrote {name}")


if __name__ == "__main__":
    main()
