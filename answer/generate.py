"""Answer a question from the annual reports, citing (company, fiscal year, page) for every claim.

    answerer = Answerer()
    result = answerer.answer("What was TCS's consolidated revenue from operations in FY25?")
    result["answer"]     'TCS's consolidated revenue ... was INR 2,55,324 crore [TCS FY25, p. 179].'
    result["value"], result["unit"], result["not_found"], result["citations"], ...

Steps:
  1. lookups: one filtered retrieval per report the question names (answer/query.py), with
     the default config (hybrid + MiniLM reranker), deduplicated, best first.
  2. Nothing retrieved (e.g. a year after the corpus) -> "Not found in the reports", no LLM call.
  3. The LLM gets the sources numbered [S1]..[Sn] and returns JSON:
       {"answer": text with [S#] markers, "value": number|null, "unit": str|null,
        "not_found": bool}
     not_found -> the answer is exactly "Not found in the reports".
  4. Markers become citations in code (answer/citations.py).
Arithmetic is done by the LLM in Phase 3 (the baseline); Phase 4 adds a calculate tool.
"""
import json
import re
import time
from dataclasses import replace

from answer.citations import page_label, resolve
from answer.query import available_reports, lookups
from llm.client import LLM
from retrieval.config import RetrievalConfig
from retrieval.retriever import Retriever

NOT_FOUND = "Not found in the reports"
MAX_SOURCES = 12   # total passages in the prompt; ~3k tokens against Groq's 8k tokens a minute
MIN_PER_REPORT = 3

SYSTEM_PROMPT = """You answer questions about the annual reports of Indian companies, using ONLY the numbered sources given. Never use outside knowledge.

Rules:
1. Cite every factual claim and every number with the marker of the source it comes from, right after the claim, e.g. "Revenue was INR 2,55,324 crore [S2]." Use only the markers given. Never write page numbers yourself.
2. Copy figures exactly as printed and give their unit (INR crore, INR million, USD million, %, employees, ...). Indian digit grouping: 2,55,324 = 255324. Check the table's units line. Write currency as INR or USD: in these PDFs the rupee sign often comes out as another character (` or C, H, I, K before an amount or "in million").
3. Prefer consolidated figures unless the question asks for standalone. Make sure each figure is for the company and fiscal year asked (FY25 = year ended March 31, 2025); tables often show the previous year beside the current one.
4. For a calculation, state the inputs with their citations, then the formula and the result.
5. If the sources do not contain the information needed, set "not_found": true. Do not guess, and do not answer about a different company, period or metric than the one asked.

Return a JSON object:
{"answer": "<the answer in 1-4 sentences, with [S#] markers>",
 "value": <the single headline number of the answer as a plain number with no commas, or null if the answer is not one number (a name, a ranking, a comparison of several companies)>,
 "unit": "<unit of value, e.g. INR crore, %, employees; null if value is null>",
 "not_found": <true or false>}"""


def format_source(n: int, hit: dict) -> str:
    m = hit["metadata"]
    return (f"[S{n}] {m['company']} {m['fiscal_year']} annual report, "
            f"{page_label(m['printed_page'], m['pdf_page'])}\n{hit['text']}")


def parse_reply(text: str) -> dict:
    """The model's JSON, tolerating code fences or text around the object."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise ValueError(f"reply is not JSON: {text[:200]!r}") from None
        data = json.loads(match.group(0))
    value = data.get("value")
    if isinstance(value, str):  # "2,55,324" or "13.3%"
        cleaned = re.sub(r"[,%\s]", "", value)
        try:
            value = float(cleaned)
        except ValueError:
            value = None
    return {"answer": str(data.get("answer") or ""), "value": value,
            "unit": data.get("unit"), "not_found": bool(data.get("not_found"))}


class Answerer:
    def __init__(self, retriever: Retriever | None = None, llm: LLM | None = None,
                 config: RetrievalConfig = RetrievalConfig(), reports: set | None = None):
        self.retriever = retriever or Retriever()
        self.llm = llm or LLM()
        self.config = config
        self.reports = reports if reports is not None else available_reports()

    def retrieve(self, question: str) -> tuple[list, list[dict]]:
        """Sources for the question: each lookup's top hits, deduplicated, interleaved so every
        report keeps its best passages when the total is capped."""
        plan = lookups(question, self.reports)
        if not plan:
            return plan, []
        per_report = max(MIN_PER_REPORT, min(self.config.top_k, MAX_SOURCES // len(plan)))
        config = replace(self.config, top_k=per_report)
        ranked = [self.retriever.retrieve(lk.query, lk.filters, config) for lk in plan]
        sources, seen = [], set()
        for rank in range(per_report):
            for hits in ranked:
                if rank < len(hits) and hits[rank]["id"] not in seen:
                    seen.add(hits[rank]["id"])
                    sources.append(hits[rank])
        return plan, sources

    def answer(self, question: str) -> dict:
        started = time.perf_counter()
        plan, sources = self.retrieve(question)
        retrieval_s = time.perf_counter() - started
        result = {"question": question, "lookups": [lk.__dict__ for lk in plan],
                  "sources": [{"id": s["id"], "score": s["score"], **{k: s["metadata"][k] for k in
                               ("company", "fiscal_year", "pdf_page", "printed_page", "section")}}
                              for s in sources],
                  "retrieval_s": round(retrieval_s, 2), "provider": None, "model": None, "cached": None}
        if not sources:
            return {**result, **self._not_found(), "reason": "no report covers the question"}

        context = "\n\n".join(format_source(n, s) for n, s in enumerate(sources, start=1))
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"Sources:\n\n{context}\n\nQuestion: {question}"}]
        reply = self.llm.complete(messages, json_mode=True, max_tokens=2048)
        result.update(provider=reply.provider, model=reply.model, cached=reply.cached,
                      llm_s=reply.seconds, usage=reply.usage)
        try:
            parsed = parse_reply(reply.text)
        except (ValueError, json.JSONDecodeError) as error:
            return {**result, **self._not_found(), "reason": f"unparseable reply: {error}",
                    "raw_reply": reply.text}
        if parsed["not_found"]:
            return {**result, **self._not_found(), "reason": "model found no answer in the sources"}
        text, citations, invalid = resolve(parsed["answer"], sources)
        return {**result, "answer": text, "value": parsed["value"], "unit": parsed["unit"],
                "not_found": False, "citations": citations, "invalid_markers": invalid,
                "uncited": not citations}

    @staticmethod
    def _not_found() -> dict:
        return {"answer": NOT_FOUND, "value": None, "unit": None, "not_found": True,
                "citations": [], "invalid_markers": [], "uncited": False}
