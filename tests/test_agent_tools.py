"""Agent tools (get_table, retrieve) and the resolution rules (basis, restated figures)."""
from agent.resolve import resolve
from agent.tools import Tools


def source(fy, page=1):
    return {"id": f"{fy}-{page}", "text": "", "metadata": {"company": "Wipro", "fiscal_year": fy, "pdf_page": page}}


SOURCES = [source("FY24", 248), source("FY25", 273), source("FY25", 150)]


def test_restated_figure_from_the_later_report_wins_with_a_note():
    # q27: FY24 EPS is 20.89 in the FY24 report, 10.44 (restated for a 1:1 bonus) in FY25's
    cands = [{"name": "eps_24", "value": 20.89, "unit": "INR", "basis": "consolidated", "source": 1},
             {"name": "eps_24", "value": 10.44, "unit": "INR", "basis": "consolidated", "source": 2}]
    resolved, missing = resolve([{"name": "eps_24"}], cands, SOURCES)
    assert resolved["eps_24"]["value"] == 10.44 and resolved["eps_24"]["report"] == "FY25"
    assert "restated" in resolved["eps_24"]["notes"][0] and "20.89" in resolved["eps_24"]["notes"][0]
    assert missing == []


def test_same_figure_in_both_reports_gives_no_note():
    cands = [{"name": "rev_24", "value": 897603, "unit": "INR million", "basis": "consolidated", "source": 1},
             {"name": "rev_24", "value": 89760.3, "unit": "INR crore", "basis": "consolidated", "source": 2}]
    resolved, _ = resolve([{"name": "rev_24"}], cands, SOURCES)
    assert resolved["rev_24"]["source"] == 2 and resolved["rev_24"]["notes"] == []


def test_consolidated_by_default_and_standalone_mentioned():
    cands = [{"name": "rev", "value": 100, "unit": "INR crore", "basis": "standalone", "source": 3},
             {"name": "rev", "value": 120, "unit": "INR crore", "basis": "consolidated", "source": 2}]
    resolved, _ = resolve([{"name": "rev"}], cands, SOURCES)
    assert resolved["rev"]["value"] == 120
    assert resolved["rev"]["notes"] == ["standalone figure also reported: 100 INR crore [S3]; consolidated used"]
    asked, _ = resolve([{"name": "rev", "basis": "standalone"}], cands, SOURCES)
    assert asked["rev"]["value"] == 100


def test_only_other_basis_found_is_used_and_flagged():
    cands = [{"name": "roe", "value": 65.1, "unit": "%", "basis": "standalone", "source": 2}]
    resolved, _ = resolve([{"name": "roe"}], cands, SOURCES)
    assert resolved["roe"]["value"] == 65.1 and "no consolidated figure found" in resolved["roe"]["notes"][0]


def test_missing_and_invalid_sources():
    cands = [{"name": "a", "value": None, "source": 1}, {"name": "b", "value": 5, "source": 9}]
    resolved, missing = resolve([{"name": "a"}, {"name": "b"}, {"name": "c"}], cands, SOURCES)
    assert resolved == {} and missing == ["a", "b", "c"]


def test_values_are_checked_against_the_cited_passage():
    from agent.resolve import verify_sources
    sources = [{"text": "Basic | 20.89 | 20.73"}, {"text": "Basic | 12.56 | 10.44"},
               {"text": "Revenue | 2,55,324"}]
    checked = verify_sources([
        {"name": "eps_24", "value": 20.89, "source": 2},      # wrong passage: moved to 1
        {"name": "eps_25", "value": 12.56, "source": 2},      # right
        {"name": "rev", "value": 255324.0, "source": 3},      # Indian grouping still matches
        {"name": "rev_cr", "value": 25532.4, "source": 3},    # converted by the model: kept, unverified
        {"name": "x", "value": 1.0, "source": 9}], sources)   # bad source and printed nowhere: dropped
    assert [(c["name"], c["source"], c["verified"]) for c in checked] == [
        ("eps_24", 1, True), ("eps_25", 2, True), ("rev", 3, True), ("rev_cr", 3, False)]
    assert checked[0]["moved_from"] == 2


def test_get_table_follows_continuations():
    def table(tid, page, cont=None):
        return ({"id": tid, "company": "TCS", "fiscal_year": "FY25", "document_part": "", "section": "Trend",
                 "pdf_page": page, "printed_page": str(page - 3), "caption": "", "units": "",
                 "continues_table_id": cont, "columns": ["Item", "FY25"],
                 "rows": [{"cells": ["Headcount", "607,979"], "is_total_candidate": False}]}, "INR crore")

    tools = Tools(retriever=object(), tables={"T1": table("T1", 95), "T2": table("T2", 96, "T1")})
    parts = tools.get_table("T1")
    assert [p["metadata"]["pdf_page"] for p in parts] == [95, 96]
    assert "Headcount | 607,979" in parts[0]["text"] and parts[1]["metadata"]["printed_page"] == "93"
    assert tools.get_table("nope") == []


def test_retrieve_passes_filters_and_top_k():
    class FakeRetriever:
        def retrieve(self, query, filters, config):
            self.seen = (query, filters, config.top_k)
            return []

    fake = FakeRetriever()
    Tools(retriever=fake).retrieve("revenue", "TCS", "FY25", top_k=4)
    assert fake.seen == ("revenue", {"company": "TCS", "fiscal_year": "FY25"}, 4)
