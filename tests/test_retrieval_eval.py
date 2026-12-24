import json
from pathlib import Path

import pytest

from eval.retrieval_eval import first_rank, hit_rates, mrr, per_company_query, run_config
from retrieval.config import RetrievalConfig


def hit(company, fy, page, rank):
    return {"metadata": {"company": company, "fiscal_year": fy, "pdf_page": page}, "rank": rank}


def test_first_rank_matches_report_and_page():
    hits = [hit("TCS", "FY24", 182, 1), hit("TCS", "FY25", 182, 2), hit("TCS", "FY25", 182, 3)]
    assert first_rank(hits, "TCS", "FY25", 182) == 2   # FY24's page 182 is a different page
    assert first_rank(hits, "Wipro", "FY25", 182) is None


@pytest.mark.parametrize("question, expected", [
    ("Compare the attrition rates of Infosys, TCS and Wipro for FY25. Which was lowest?",
     "Compare the attrition rates of TCS for FY25. Which was lowest?"),
    ("Rank Infosys, TCS and Wipro by FY25 net profit margin.", "Rank TCS by FY25 net profit margin."),
    ("Which of the three companies had the largest employee headcount at the end of FY25?",
     "Which of TCS had the largest employee headcount at the end of FY25?"),
    ("Which company reported the highest operating margin in FY25?",
     "Which TCS reported the highest operating margin in FY25?"),
])
def test_per_company_query(question, expected):
    assert per_company_query(question, "TCS") == expected


def test_per_company_query_refuses_to_pass_a_question_through_unchanged():
    with pytest.raises(ValueError):
        per_company_query("What was TCS's revenue in FY25?", "TCS")


def test_every_cross_company_question_in_the_eval_set_is_rewritten():
    path = Path(__file__).resolve().parent.parent / "eval" / "questions.json"
    for q in json.loads(path.read_text(encoding="utf-8"))["questions"]:
        if q["type"] == "cross_company":
            for s in q["sources"]:
                assert s["company"] in per_company_query(q["question"], s["company"])


QUESTIONS = [
    {"id": "q1", "type": "lookup", "question": "revenue",
     "sources": [{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 1}]},
    {"id": "q2", "type": "cross_company", "question": "margin of Infosys, TCS and Wipro",
     "sources": [{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 2},
                 {"company": "Wipro", "fiscal_year": "FY25", "pdf_page": 9}]},
]


class FakeRetriever:
    """TCS FY25: page 2 at rank 1, page 1 at rank 6. Wipro: page 9 only for a per-company query."""

    def __init__(self):
        self.calls = []

    def retrieve(self, query, filters, config):
        self.calls.append((query, filters))
        if filters and filters["company"] == "Wipro":
            return [hit("Wipro", "FY25", 9, 1)] if "Infosys" not in query else []
        return [hit("TCS", "FY25", 2, 1)] + [hit("TCS", "FY25", 50 + r, r) for r in range(2, 6)] + [hit("TCS", "FY25", 1, 6)]


def test_run_config_raw_and_per_company():
    retriever = FakeRetriever()
    result = run_config(retriever, QUESTIONS, RetrievalConfig(mode="bm25"))
    tcs, wipro = {"company": "TCS", "fiscal_year": "FY25"}, {"company": "Wipro", "fiscal_year": "FY25"}
    assert retriever.calls == [("revenue", tcs), ("revenue", None),
                               ("margin of Infosys, TCS and Wipro", tcs), ("margin of TCS", tcs),
                               ("margin of Infosys, TCS and Wipro", wipro), ("margin of Wipro", wipro),
                               ("margin of Infosys, TCS and Wipro", None)]
    assert len(result["latencies"]) == 5  # filtered calls only
    raw, agent = result["raw"], result["agent"]
    assert hit_rates(raw, QUESTIONS, 5) == (1 / 3, 0.0)       # only q2's TCS page in the top 5
    assert hit_rates(raw, QUESTIONS, 10) == (2 / 3, 0.5)      # q2 misses Wipro
    assert hit_rates(agent, QUESTIONS, 10) == (1.0, 1.0)      # per-company query finds Wipro
    assert mrr(raw) == (1 / 6 + 1 + 0) / 3
    # per_company covers cross-company sources only
    assert set(result["per_company"]) == {k for k in raw if k[0] == "q2"}
