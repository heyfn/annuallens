"""Early retrieval eval: is the correct page in the top 5 / top 10, for every configuration?

For each answerable question in eval/questions.json, its sources are grouped by report
(company, fiscal year), and the question is run once per report with that report as the
filter: the sub-lookup the Phase 4 agent will make. A source is a hit at k when a chunk
from its pdf_page is in the top k. A question is a hit when all its sources are.

Cross-company questions are scored two ways:
  raw          the question as written ("Compare ... Infosys, TCS and Wipro ...")
  per-company  the list of companies replaced by the one being looked up ("Compare ... TCS
               ..."), a deterministic stand-in for the agent's sub-queries (no LLM, no
               hand-written queries)
"Agent-style" numbers use per-company queries for cross-company questions, raw for the rest.
An unfiltered run (all six reports, raw questions) shows what the filters are worth.
Not-found questions have no correct page and are left to the answer eval.

Usage:
    python -m eval.retrieval_eval                      # every config, writes eval/retrieval_results.md
    python -m eval.retrieval_eval --configs bm25 hybrid
"""
import argparse
import json
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path

from retrieval.config import BGE_RERANKER, MINILM_RERANKER, RetrievalConfig
from retrieval.retriever import Retriever

EVAL_DIR = Path(__file__).resolve().parent
QUESTIONS = EVAL_DIR / "questions.json"
RESULTS = EVAL_DIR / "retrieval_results.md"
TOP_K = 10

CONFIGS = {
    "bm25": RetrievalConfig(mode="bm25", top_k=TOP_K),
    "vector": RetrievalConfig(mode="vector", top_k=TOP_K),
    "vector, all row groups": RetrievalConfig(mode="vector", top_k=TOP_K, one_per_table=False),
    "hybrid": RetrievalConfig(mode="hybrid", top_k=TOP_K),
    "hybrid, all row groups": RetrievalConfig(mode="hybrid", top_k=TOP_K, one_per_table=False),
    "rerank bge top30/512": RetrievalConfig(rerank_top=30, reranker_model=BGE_RERANKER, rerank_max_length=512, top_k=TOP_K),
    "rerank bge top15/512": RetrievalConfig(rerank_top=15, reranker_model=BGE_RERANKER, rerank_max_length=512, top_k=TOP_K),
    "rerank bge top15/256": RetrievalConfig(rerank_top=15, reranker_model=BGE_RERANKER, rerank_max_length=256, top_k=TOP_K),
    "rerank minilm top30/256": RetrievalConfig(rerank_top=30, reranker_model=MINILM_RERANKER, rerank_max_length=256, top_k=TOP_K),
    "rerank minilm top15/256": RetrievalConfig(rerank_top=15, reranker_model=MINILM_RERANKER, rerank_max_length=256, top_k=TOP_K),
}

# What a plain run measures. The bge and MiniLM-top30 rerankers stay runnable with --configs,
# but are left out: they miss the 2 s target (see EARLIER_RERANKERS).
DEFAULT_CONFIGS = ["bm25", "vector", "vector, all row groups", "hybrid", "hybrid, all row groups",
                   "rerank minilm top15/256"]

EARLIER_RERANKERS = """## Reranker options: earlier run (27-question set, 25 answerable, 38 sources)

Measured before one-per-table and before q28-q61 were added, so not comparable row for row
with the tables above; kept for the latency. Agent-style, filtered.

| Config | Source hit@5 | Source hit@10 | MRR@10 | Median latency | p90 latency |
|---|---|---|---|---|---|
| hybrid (no reranker) | 37% | 47% | 0.26 | 145 ms | 196 ms |
| rerank bge top30/512 | 39% | 50% | 0.28 | 35.7 s | 51.9 s |
| rerank bge top15/512 | 39% | 47% | 0.27 | 14.3 s | 19.0 s |
| rerank bge top15/256 | 34% | 45% | 0.26 | 7.4 s | 14.4 s |
| rerank minilm top30/256 | 39% | 47% | 0.26 | 2.9 s | 3.4 s |
| rerank minilm top15/256 | 37% | 50% | 0.27 | 1.4 s | 1.5 s |
"""

COMPANY = r"(?:Infosys|TCS|Wipro)"
COMPANY_LIST = re.compile(rf"\b{COMPANY}(?:\s*,\s*{COMPANY})*,?\s+and\s+{COMPANY}\b"
                          r"|\bthe three companies\b|(?<=[Ww]hich )company\b")


def per_company_query(question: str, company: str) -> str:
    """'Compare the attrition rates of Infosys, TCS and Wipro for FY25.' ->
    'Compare the attrition rates of TCS for FY25.'
    'Which company reported the highest operating margin?' -> 'Which TCS reported ...'"""
    rewritten = COMPANY_LIST.sub(company, question)
    if rewritten == question:
        raise ValueError(f"no list of companies to replace in: {question!r}")
    return rewritten


def source_key(s: dict) -> tuple:
    return (s["company"], s["fiscal_year"], s["pdf_page"])


def first_rank(hits: list[dict], company: str, fy: str, pdf_page: int) -> int | None:
    """Rank of the first hit on that page of that report, or None if not retrieved."""
    for h in hits:
        m = h["metadata"]
        if m["company"] == company and m["fiscal_year"] == fy and m["pdf_page"] == pdf_page:
            return h["rank"]
    return None


def run_config(retriever, questions: list[dict], config: RetrievalConfig) -> dict:
    """Ranks per (question id, source) for: raw filtered, per-company filtered (cross-company
    questions only), raw unfiltered; plus the latency of every filtered call."""
    raw, per_company, unfiltered, latencies = {}, {}, {}, []

    def timed(query, filters):
        start = time.perf_counter()
        hits = retriever.retrieve(query, filters, config)
        latencies.append(time.perf_counter() - start)
        return hits

    for q in questions:
        by_report = defaultdict(list)
        for s in q["sources"]:
            by_report[(s["company"], s["fiscal_year"])].append(s)
        for (company, fy), sources in by_report.items():
            filters = {"company": company, "fiscal_year": fy}
            hits = timed(q["question"], filters)
            for s in sources:
                raw[(q["id"], source_key(s))] = first_rank(hits, company, fy, s["pdf_page"])
            if q["type"] == "cross_company":
                hits = timed(per_company_query(q["question"], company), filters)
                for s in sources:
                    per_company[(q["id"], source_key(s))] = first_rank(hits, company, fy, s["pdf_page"])
        hits = retriever.retrieve(q["question"], None, config)
        for s in q["sources"]:
            unfiltered[(q["id"], source_key(s))] = first_rank(hits, s["company"], s["fiscal_year"], s["pdf_page"])
    return {"raw": raw, "per_company": per_company, "agent": {**raw, **per_company},
            "unfiltered": unfiltered, "latencies": latencies}


def hit_rates(ranks: dict, questions: list[dict], k: int) -> tuple[float, float]:
    """(share of sources hit at k, share of questions with every source hit at k), over the
    questions whose sources are all in `ranks`."""
    qs = [q for q in questions if all((q["id"], source_key(s)) in ranks for s in q["sources"])]
    keys = [(q["id"], source_key(s)) for q in qs for s in q["sources"]]
    hit = {key: ranks[key] is not None and ranks[key] <= k for key in keys}
    per_question = [all(hit[(q["id"], source_key(s))] for s in q["sources"]) for q in qs]
    return sum(hit.values()) / len(hit), sum(per_question) / len(per_question)


def mrr(ranks: dict) -> float:
    return statistics.mean(1 / r if r else 0.0 for r in ranks.values())


def pct(x: float) -> str:
    return f"{x:.0%}"


def ms(seconds: float) -> str:
    return f"{seconds * 1000:,.0f} ms" if seconds < 10 else f"{seconds:.1f} s"


def report(results: dict, questions: list[dict]) -> str:
    n_sources = sum(len(q["sources"]) for q in questions)
    cross = [q for q in questions if q["type"] == "cross_company"]
    n_cross = sum(len(q["sources"]) for q in cross)
    lines = [f"# Retrieval eval ({len(questions)} answerable questions, {n_sources} sources)", "",
             "One retrieval per (question, report), filtered to that report. A source is a hit at k if a "
             "chunk from its pdf_page is in the top k; a question is a hit if all its sources are. "
             f"With {n_sources} sources, one source is {100 / n_sources:.1f} points: differences under "
             "~5 points are noise. Latency: per filtered retrieval call, models already loaded, "
             "on a 2-core i3-1005G1 CPU.", "",
             "## Agent-style: per-company queries for cross-company questions", "",
             "| Config | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 | Median latency | p90 latency |",
             "|---|---|---|---|---|---|---|"]
    for name, r in results.items():
        s5, _ = hit_rates(r["agent"], questions, 5)
        s10, q10 = hit_rates(r["agent"], questions, 10)
        lat = sorted(r["latencies"])
        lines.append(f"| {name} | {pct(s5)} | {pct(s10)} | {pct(q10)} | {mrr(r['agent']):.2f} | "
                     f"{ms(statistics.median(lat))} | {ms(lat[int(0.9 * (len(lat) - 1))])} |")

    lines += ["", "## Raw questions (cross-company questions as written)", "",
              "| Config | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 |", "|---|---|---|---|---|"]
    for name, r in results.items():
        s5, _ = hit_rates(r["raw"], questions, 5)
        s10, q10 = hit_rates(r["raw"], questions, 10)
        lines.append(f"| {name} | {pct(s5)} | {pct(s10)} | {pct(q10)} | {mrr(r['raw']):.2f} |")

    lines += ["", f"## Cross-company questions only ({len(cross)} questions, {n_cross} sources)", "",
              "| Config | Raw hit@5 | Raw hit@10 | Per-company hit@5 | Per-company hit@10 |", "|---|---|---|---|---|"]
    for name, r in results.items():
        raw = {k: v for k, v in r["raw"].items() if k in r["per_company"]}
        r5, _ = hit_rates(raw, cross, 5)
        r10, _ = hit_rates(raw, cross, 10)
        p5, _ = hit_rates(r["per_company"], cross, 5)
        p10, _ = hit_rates(r["per_company"], cross, 10)
        lines.append(f"| {name} | {pct(r5)} | {pct(r10)} | {pct(p5)} | {pct(p10)} |")

    lines += ["", "## Unfiltered (all six reports, raw questions)", "",
              "| Config | Source hit@5 | Source hit@10 | Question hit@10 |", "|---|---|---|---|"]
    for name, r in results.items():
        s5, _ = hit_rates(r["unfiltered"], questions, 5)
        s10, q10 = hit_rates(r["unfiltered"], questions, 10)
        lines.append(f"| {name} | {pct(s5)} | {pct(s10)} | {pct(q10)} |")

    names = list(results)
    lines += ["", "## Agent-style source hit@5 by question type", "",
              "| Type | Sources | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for qtype in sorted({q["type"] for q in questions}):
        keys = [(q["id"], source_key(s)) for q in questions if q["type"] == qtype for s in q["sources"]]
        cells = [pct(sum(1 for k in keys if (r["agent"][k] or 99) <= 5) / len(keys)) for r in results.values()]
        lines.append(f"| {qtype} | {len(keys)} | " + " | ".join(cells) + " |")

    lines += ["", "## Rank of the correct page per source (agent-style; - = not in top 10)", "",
              "| Question | Source (report, PDF p.) | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for q in questions:
        for s in q["sources"]:
            key = (q["id"], source_key(s))
            cells = [str(r["agent"][key] or "-") for r in results.values()]
            lines.append(f"| {q['id']} {q['type']} | {s['company']} {s['fiscal_year']} p.{s['pdf_page']} | "
                         + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n\n" + EARLIER_RERANKERS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="*", default=DEFAULT_CONFIGS, choices=list(CONFIGS))
    args = ap.parse_args()

    questions = [q for q in json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"] if q["sources"]]
    retriever = Retriever()
    results = {}
    for name in args.configs:
        config = CONFIGS[name]
        retriever.retrieve("warm-up", None, config)  # load models outside timing
        start = time.perf_counter()
        results[name] = run_config(retriever, questions, config)
        print(f"{name}: done in {time.perf_counter() - start:.0f}s", flush=True)
    text = report(results, questions)
    RESULTS.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
