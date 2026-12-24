"""Early retrieval eval: is the correct page in the top 5 / top 10, for every mode?

For each answerable question in eval/questions.json, its sources are grouped by report
(company, fiscal year), and the question is run once per report with that report as the
filter: this is the sub-lookup the Phase 4 agent will make. A source is a hit at k when a
chunk from its pdf_page is in the top k. A question is a hit when all its sources are.
A second, unfiltered run (all six reports) shows what the filters are worth.
Not-found questions have no correct page and are left to the answer eval (Phase 3/5).

Usage:
    python -m eval.retrieval_eval                 # all modes, writes eval/retrieval_results.md
    python -m eval.retrieval_eval --modes bm25 vector
"""
import argparse
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

from retrieval.config import MODES, RetrievalConfig
from retrieval.retriever import Retriever

EVAL_DIR = Path(__file__).resolve().parent
QUESTIONS = EVAL_DIR / "questions.json"
RESULTS = EVAL_DIR / "retrieval_results.md"
KS = (5, 10)


def source_key(s: dict) -> tuple:
    return (s["company"], s["fiscal_year"], s["pdf_page"])


def first_rank(hits: list[dict], company: str, fy: str, pdf_page: int) -> int | None:
    """Rank of the first hit on that page of that report, or None if not retrieved."""
    for h in hits:
        m = h["metadata"]
        if m["company"] == company and m["fiscal_year"] == fy and m["pdf_page"] == pdf_page:
            return h["rank"]
    return None


def run_mode(retriever: Retriever, questions: list[dict], mode: str) -> dict:
    config = RetrievalConfig(mode=mode, top_k=max(KS))
    filtered, unfiltered, latencies = {}, {}, []
    for q in questions:
        by_report = defaultdict(list)
        for s in q["sources"]:
            by_report[(s["company"], s["fiscal_year"])].append(s)
        for (company, fy), sources in by_report.items():
            start = time.perf_counter()
            hits = retriever.retrieve(q["question"], {"company": company, "fiscal_year": fy}, config)
            latencies.append(time.perf_counter() - start)
            for s in sources:
                filtered[(q["id"], source_key(s))] = first_rank(hits, company, fy, s["pdf_page"])
        hits = retriever.retrieve(q["question"], None, config)
        for s in q["sources"]:
            unfiltered[(q["id"], source_key(s))] = first_rank(hits, s["company"], s["fiscal_year"], s["pdf_page"])
    return {"filtered": filtered, "unfiltered": unfiltered, "latencies": latencies}


def hit_rates(ranks: dict, questions: list[dict], k: int) -> tuple[float, float]:
    """(share of sources hit at k, share of questions with every source hit at k)."""
    hit = {key: r is not None and r <= k for key, r in ranks.items()}
    per_question = [all(hit[(q["id"], source_key(s))] for s in q["sources"]) for q in questions]
    return sum(hit.values()) / len(hit), sum(per_question) / len(per_question)


def mrr(ranks: dict) -> float:
    return statistics.mean(1 / r if r else 0.0 for r in ranks.values())


def pct(x: float) -> str:
    return f"{x:.0%}"


def report(results: dict, questions: list[dict]) -> str:
    n_sources = sum(len(q["sources"]) for q in questions)
    lines = [f"# Retrieval eval ({len(questions)} answerable questions, {n_sources} sources)", "",
             "Filtered: one retrieval per (question, report), filtered to that report, as the agent "
             "will do. A source is a hit at k if a chunk from its pdf_page is in the top k; a "
             "question is a hit if all its sources are. Latency: per retrieval call, models loaded.", "",
             "## Filtered by company and fiscal year", "",
             "| Mode | Source hit@5 | Source hit@10 | Question hit@5 | Question hit@10 | MRR@10 | Median latency |",
             "|---|---|---|---|---|---|---|"]
    for mode, r in results.items():
        s5, q5 = hit_rates(r["filtered"], questions, 5)
        s10, q10 = hit_rates(r["filtered"], questions, 10)
        lines.append(f"| {mode} | {pct(s5)} | {pct(s10)} | {pct(q5)} | {pct(q10)} | "
                     f"{mrr(r['filtered']):.2f} | {statistics.median(r['latencies']) * 1000:.0f} ms |")
    lines += ["", "## Unfiltered (all six reports)", "",
              "| Mode | Source hit@5 | Source hit@10 | Question hit@5 | Question hit@10 |", "|---|---|---|---|---|"]
    for mode, r in results.items():
        s5, q5 = hit_rates(r["unfiltered"], questions, 5)
        s10, q10 = hit_rates(r["unfiltered"], questions, 10)
        lines.append(f"| {mode} | {pct(s5)} | {pct(s10)} | {pct(q5)} | {pct(q10)} |")

    lines += ["", "## Filtered source hit@5 by question type", "",
              "| Type | Sources | " + " | ".join(results) + " |", "|---|---|" + "---|" * len(results)]
    for qtype in sorted({q["type"] for q in questions}):
        qs = [q for q in questions if q["type"] == qtype]
        keys = [(q["id"], source_key(s)) for q in qs for s in q["sources"]]
        cells = []
        for r in results.values():
            cells.append(pct(sum(1 for k in keys if (r["filtered"][k] or 99) <= 5) / len(keys)))
        lines.append(f"| {qtype} | {len(keys)} | " + " | ".join(cells) + " |")

    lines += ["", "## Rank of the correct page per source (filtered; - = not in top 10)", "",
              "| Question | Source (report, PDF p.) | " + " | ".join(results) + " |",
              "|---|---|" + "---|" * len(results)]
    for q in questions:
        for s in q["sources"]:
            key = (q["id"], source_key(s))
            cells = [str(r["filtered"][key] or "-") for r in results.values()]
            lines.append(f"| {q['id']} {q['type']} | {s['company']} {s['fiscal_year']} p.{s['pdf_page']} | "
                         + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="*", default=list(MODES), choices=MODES)
    args = ap.parse_args()

    questions = [q for q in json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"] if q["sources"]]
    retriever = Retriever()
    results = {}
    for mode in args.modes:
        retriever.retrieve("warm-up", None, RetrievalConfig(mode=mode))  # load models outside timing
        start = time.perf_counter()
        results[mode] = run_mode(retriever, questions, mode)
        print(f"{mode}: done in {time.perf_counter() - start:.0f}s", flush=True)
    text = report(results, questions)
    RESULTS.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
