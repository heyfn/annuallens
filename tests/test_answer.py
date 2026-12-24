"""Answer step: lookups from the question, marker -> citation mapping, not-found handling.
No models and no API calls: a fake retriever and a fake LLM."""
import json

import pytest

from answer.citations import page_label, resolve
from answer.generate import NOT_FOUND, Answerer, parse_reply
from answer.query import Lookup, lookups
from llm.client import Reply

REPORTS = {(c, fy) for c in ("Infosys", "TCS", "Wipro") for fy in ("FY24", "FY25")}


def hit(id_, company="TCS", fy="FY25", pdf_page=182, printed_page="179", score=5.0):
    return {"id": id_, "text": f"{company} {fy} annual report | Section: X\nRevenue 2,55,324",
            "score": score, "rank": 1,
            "metadata": {"company": company, "fiscal_year": fy, "pdf_page": pdf_page,
                         "printed_page": printed_page, "section": "X"}}


# ---------- lookups ----------
def test_one_company_one_year():
    assert lookups("What was TCS's revenue in FY25?", REPORTS) == [
        Lookup("What was TCS's revenue in FY25?", "TCS", "FY25")]


def test_cross_year_gives_one_lookup_per_report():
    plan = lookups("How did TCS's operating margin change from FY24 to FY25?", REPORTS)
    assert [(lk.company, lk.fiscal_year) for lk in plan] == [("TCS", "FY24"), ("TCS", "FY25")]


def test_company_list_is_rewritten_per_company():
    plan = lookups("Compare employee attrition at Infosys and Wipro in FY24.", REPORTS)
    assert [lk.query for lk in plan] == ["Compare employee attrition at Infosys in FY24.",
                                         "Compare employee attrition at Wipro in FY24."]


def test_no_company_named_means_every_company():
    plan = lookups("Which company reported the highest operating margin in FY25?", REPORTS)
    assert [lk.company for lk in plan] == ["Infosys", "TCS", "Wipro"]
    assert plan[1].query == "Which TCS reported the highest operating margin in FY25?"
    unknown = lookups("What was HCLTech's revenue in FY25?", REPORTS)  # no list: raw question
    assert {lk.query for lk in unknown} == {"What was HCLTech's revenue in FY25?"}


def test_alias_and_year_formats():
    plan = lookups("Tata Consultancy Services dividend for 2023-24", REPORTS)
    assert [(lk.company, lk.fiscal_year) for lk in plan] == [("TCS", "FY24")]


def test_years_outside_the_corpus():
    assert lookups("TCS revenue for the quarter ended June 30, 2025?", REPORTS) == []  # FY26
    fy23 = lookups("What was Wipro's revenue in FY23?", REPORTS)  # comparative column of FY24
    assert [(lk.company, lk.fiscal_year) for lk in fy23] == [("Wipro", "FY24")]


# ---------- citations ----------
def test_page_labels():
    assert page_label("179", 182) == "p. 179"
    assert page_label("42-43", 30) == "pp. 42-43"
    assert page_label("", 15) == "PDF p. 15"


def test_markers_become_citations_and_unknown_ones_are_dropped():
    sources = [hit("a"), hit("b", "Wipro", "FY25", 272, "", 3.0)]
    text, cites, invalid = resolve("TCS earned 255,324 [S1]. Wipro too [S2, S1]. Bogus [S7].", sources)
    assert text == ("TCS earned 255,324 [TCS FY25, p. 179]. Wipro too [Wipro FY25, PDF p. 272; "
                    "TCS FY25, p. 179]. Bogus.")
    assert [c["label"] for c in cites] == ["TCS FY25, p. 179", "Wipro FY25, PDF p. 272"]
    assert cites[1]["printed_page"] is None and cites[1]["pdf_page"] == 272
    assert invalid == ["S7"]
    adjacent, _, _ = resolve("Revenue [S1][S2].", sources)
    assert adjacent == "Revenue [TCS FY25, p. 179; Wipro FY25, PDF p. 272]."


def test_marker_forms_seen_in_real_replies():
    sources = [hit("a"), hit("b", pdf_page=96, printed_page="93")]
    spaced, cites, _ = resolve("An AI-first approach\u202f[ S1 ]", sources)
    assert spaced == "An AI-first approach\u202f[TCS FY25, p. 179]" and len(cites) == 1
    formula, cites, _ = resolve("a decline of 39.9% [(12.56-20.89)/20.89 × 100, S2, S1].", sources)
    assert formula == "a decline of 39.9% ((12.56-20.89)/20.89 × 100) [TCS FY25, p. 93; TCS FY25, p. 179]."
    assert len(cites) == 2


# ---------- reply parsing ----------
def test_parse_reply_tolerates_fences_and_string_numbers():
    parsed = parse_reply('```json\n{"answer": "x [S1]", "value": "2,55,324", "unit": "INR crore", '
                         '"not_found": false}\n```')
    assert parsed["value"] == 255324.0 and parsed["not_found"] is False
    assert parse_reply('Here: {"answer": "", "value": null, "not_found": true}')["not_found"]


# ---------- the whole step ----------
class FakeRetriever:
    def __init__(self, hits_by_report):
        self.hits_by_report, self.calls = hits_by_report, []

    def retrieve(self, query, filters, config):
        self.calls.append((query, filters, config.top_k))
        return self.hits_by_report.get((filters["company"], filters["fiscal_year"]), [])[:config.top_k]


class FakeLLM:
    def __init__(self, reply: dict):
        self.reply, self.messages = reply, None

    def complete(self, messages, **kwargs):
        self.messages = messages
        return Reply(text=json.dumps(self.reply), provider="fake", model="fake-1")


def test_answer_with_citations():
    retriever = FakeRetriever({("TCS", "FY25"): [hit("a"), hit("b", pdf_page=96, printed_page="93")]})
    llm = FakeLLM({"answer": "Revenue was INR 2,55,324 crore [S1].", "value": 255324,
                   "unit": "INR crore", "not_found": False})
    result = Answerer(retriever, llm, reports=REPORTS).answer("What was TCS's revenue in FY25?")
    assert result["answer"] == "Revenue was INR 2,55,324 crore [TCS FY25, p. 179]."
    assert result["value"] == 255324 and result["citations"][0]["pdf_page"] == 182
    assert "[S2] TCS FY25 annual report, p. 93" in llm.messages[1]["content"]
    assert retriever.calls[0][2] == 8  # one report: the config's top_k


def test_sources_are_interleaved_across_reports():
    retriever = FakeRetriever({(c, "FY25"): [hit(f"{c}{i}", c) for i in range(8)]
                               for c in ("Infosys", "TCS", "Wipro")})
    llm = FakeLLM({"answer": "x [S1]", "value": None, "unit": None, "not_found": False})
    result = Answerer(retriever, llm, reports=REPORTS).answer("Rank Infosys, TCS and Wipro by FY25 margin.")
    assert [s["id"] for s in result["sources"]][:3] == ["Infosys0", "TCS0", "Wipro0"]
    assert len(result["sources"]) == 12 and retriever.calls[0][2] == 4


def test_model_not_found_gives_the_fixed_answer():
    retriever = FakeRetriever({("TCS", "FY25"): [hit("a")]})
    llm = FakeLLM({"answer": "The sources do not say.", "value": None, "unit": None, "not_found": True})
    result = Answerer(retriever, llm, reports=REPORTS).answer("What was TCS's revenue in FY25?")
    assert result["answer"] == NOT_FOUND and result["citations"] == []


def test_nothing_retrieved_skips_the_llm():
    class NoLLM:
        def complete(self, *a, **k):
            pytest.fail("LLM must not be called")

    result = Answerer(FakeRetriever({}), NoLLM(), reports=REPORTS).answer(
        "What was TCS's revenue for the quarter ended June 30, 2025?")
    assert result["answer"] == NOT_FOUND and result["provider"] is None
