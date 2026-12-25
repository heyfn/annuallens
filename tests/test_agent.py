"""Agent pipeline with a scripted fake LLM and fake tools: no models, no API calls."""
import json

import pytest

from agent.agent import Agent, number
from answer.generate import NOT_FOUND
from llm.client import Reply

REPORTS = {(c, fy) for c in ("Infosys", "TCS", "Wipro") for fy in ("FY24", "FY25")}


def passage(id_, company, fy, page, printed, text="", table_id=""):
    return {"id": id_, "text": text, "score": 1.0,
            "metadata": {"company": company, "fiscal_year": fy, "pdf_page": page, "printed_page": printed,
                         "section": "S", "table_id": table_id}}


class FakeTools:
    def __init__(self, by_report, tables=None):
        self.by_report, self.tables, self.calls = by_report, tables or {}, []

    def retrieve(self, query, company, fy, top_k=None):
        self.calls.append((query, company, fy))
        return self.by_report.get((company, fy), [])[:top_k]

    def get_table(self, table_id):
        return self.tables.get(table_id, [])


class ScriptedLLM:
    """Answers by step, recognised from the system prompt."""

    def __init__(self, **replies):
        self.replies, self.seen = replies, []

    def complete(self, messages, **kwargs):
        system = messages[0]["content"]
        step = ("plan" if system.startswith("You plan") else "compose" if system.startswith("You write")
                else "extract")
        if step == "extract" and self.seen.count("extract") >= 1 and "retry" in self.replies:
            step = "retry"
        self.seen.append(step)
        return Reply(text=json.dumps(self.replies[step]), provider="fake", model="fake-1")


Q27 = "By what percentage did Wipro's consolidated basic EPS change from FY24 to FY25?"
PLAN_Q27 = {"answerable": True, "final": "eps_change",
            "variables": [{"name": "eps_25", "company": "Wipro", "period": "FY25", "metric": "basic EPS",
                           "basis": "consolidated", "query": "Wipro basic EPS FY25"},
                          {"name": "eps_24", "company": "Wipro", "period": "FY24", "metric": "basic EPS",
                           "basis": "consolidated", "query": "Wipro basic EPS FY24"}],
            "calculations": [{"name": "eps_change", "expression": "pct_change(eps_25, eps_24)", "unit": "%"}]}


def test_q27_restated_eps_is_used_and_explained():
    tools = FakeTools({("Wipro", "FY25"): [passage("p273", "Wipro", "FY25", 273, "287")],
                       ("Wipro", "FY24"): [passage("p248", "Wipro", "FY24", 248, "258")]})
    llm = ScriptedLLM(
        plan=PLAN_Q27,
        extract={"candidates": [
            {"name": "eps_25", "value": "12.56", "unit": "INR", "basis": "consolidated", "source": 1},
            {"name": "eps_24", "value": 10.44, "unit": "INR", "basis": "consolidated", "source": 1},
            {"name": "eps_24", "value": 20.89, "unit": "INR", "basis": "consolidated", "source": 2}],
            "missing": []},
        compose={"answer": "EPS rose 20.31% [S1], using FY24 EPS as restated in the FY25 report [S1] "
                           "(the FY24 report showed 20.89 [S2]).", "not_found": False})
    result = Agent(tools, llm, REPORTS).answer(Q27)
    assert round(result["value"], 2) == 20.31 and result["unit"] == "%"
    assert llm.seen == ["plan", "extract", "compose"]
    # eps_24 is looked up in its own report and in FY25's (the comparative column); eps_25 in FY25's only
    assert {(c, fy) for _, c, fy in tools.calls} == {("Wipro", "FY25"), ("Wipro", "FY24")}
    resolved = next(s for s in result["steps"] if s["step"] == "resolve")["values"]
    assert resolved["eps_24"]["value"] == 10.44 and "restated" in resolved["eps_24"]["notes"][0]
    assert [c["label"] for c in result["citations"]] == ["Wipro FY25, p. 287", "Wipro FY24, p. 258"]


def test_plan_problems_and_one_replan():
    from agent.agent import plan_problems
    broken = {"answerable": True, "final": "chg",
              "variables": [{"name": "rev_24", "company": "Wipro", "period": "FY24"}],
              "calculations": [{"name": "rev_25", "expression": "<placeholder>"},
                               {"name": "chg", "expression": "pct_change(rev_25x, rev_24)"}]}
    problems = plan_problems(broken)
    assert len(problems) == 2 and "does not parse" in problems[0] and "rev_25x" in problems[1]
    assert plan_problems(PLAN_Q27) == []
    assert plan_problems({"answerable": False}) == []

    class TwoPlans(ScriptedLLM):
        def complete(self, messages, **kwargs):
            if messages[0]["content"].startswith("You plan") and "plan" not in self.seen:
                self.seen.append("plan")
                return Reply(text=json.dumps(broken), provider="fake", model="fake-1")
            if messages[0]["content"].startswith("You plan"):
                assert "previous plan was invalid" in messages[1]["content"]
            return super().complete(messages, **kwargs)

    tools = FakeTools({("Wipro", "FY25"): [passage("p273", "Wipro", "FY25", 273, "287")],
                       ("Wipro", "FY24"): [passage("p248", "Wipro", "FY24", 248, "258")]})
    llm = TwoPlans(plan=PLAN_Q27, extract={"candidates": [
        {"name": "eps_25", "value": 12.56, "unit": "INR", "basis": "consolidated", "source": 1},
        {"name": "eps_24", "value": 10.44, "unit": "INR", "basis": "consolidated", "source": 1}], "missing": []},
        compose={"answer": "EPS rose 20.31% [S1].", "not_found": False})
    result = Agent(tools, llm, REPORTS).answer(Q27)
    assert llm.seen[:2] == ["plan", "plan"] and round(result["value"], 2) == 20.31


def test_notes_are_added_in_code_when_the_answer_omits_them():
    from agent.agent import add_notes
    variables = [{"name": "eps_24", "company": "Wipro", "period": "FY24", "metric": "basic EPS"},
                 {"name": "rev", "company": "TCS", "period": "FY25", "metric": "revenue", "basis": "consolidated"}]
    resolved = {"eps_24": {"value": 10.44, "unit": "INR", "source": 2, "report": "FY25",
                           "restated_from": {"value": 20.89, "unit": "INR", "source": 1, "report": "FY24"}},
                "rev": {"value": 255324.0, "unit": "INR crore", "source": 3, "basis": "consolidated",
                        "report": "FY25", "other_basis": {"value": 214853.0, "unit": "INR crore",
                                                          "basis": "standalone", "source": 4}}}
    out = add_notes("EPS rose 20.31% [S2].", variables, resolved)
    assert ("Note: Wipro's FY24 basic EPS is the restated figure from the FY25 report, 10.44 INR [S2]; "
            "the FY24 report showed 20.89 INR [S1].") in out
    assert "the standalone figure is 214,853 INR crore [S4]" in out
    already = add_notes("EPS rose 20.31% using the restated FY24 EPS; standalone revenue was lower.",
                        variables, resolved)
    assert "Note:" not in already


def test_plain_lookup_takes_two_calls():
    tools = FakeTools({("TCS", "FY25"): [passage("p182", "TCS", "FY25", 182, "179")]})
    llm = ScriptedLLM(
        plan={"answerable": True, "final": "rev", "calculations": [],
              "variables": [{"name": "rev", "company": "TCS", "period": "FY25", "metric": "revenue",
                             "basis": "consolidated", "query": "TCS revenue FY25"}]},
        extract={"candidates": [{"name": "rev", "value": "2,55,324", "unit": "INR crore",
                                 "basis": "consolidated", "source": 1}], "missing": [],
                 "answer": "Revenue was INR 2,55,324 crore [S1].", "not_found": False})
    result = Agent(tools, llm, REPORTS).answer("What was TCS's revenue in FY25?")
    assert llm.seen == ["plan", "extract"] and result["llm_calls"] == 2
    assert result["value"] == 255324 and result["answer"] == "Revenue was INR 2,55,324 crore [TCS FY25, p. 179]."


def test_unanswerable_plan_stops_after_one_call():
    llm = ScriptedLLM(plan={"answerable": False, "variables": [], "calculations": [], "final": None})
    result = Agent(FakeTools({}), llm, REPORTS).answer("What was HCLTech's revenue in FY25?")
    assert result["answer"] == NOT_FOUND and llm.seen == ["plan"]


def test_missing_value_triggers_one_get_table_retry():
    head = passage("g1", "TCS", "FY25", 96, "93", "rows 1-12", table_id="T7")
    full = passage("table:T7", "TCS", "FY25", 96, "93", "Headcount | 607,979", table_id="T7")
    tools = FakeTools({("TCS", "FY25"): [head]}, tables={"T7": [full]})
    llm = ScriptedLLM(
        plan={"answerable": True, "final": "heads", "calculations": [],
              "variables": [{"name": "heads", "company": "TCS", "period": "FY25", "metric": "headcount",
                             "basis": None, "query": "TCS headcount"}]},
        extract={"candidates": [], "missing": [{"name": "heads", "query": None, "table_id": "T7"}],
                 "answer": "", "not_found": True},
        retry={"candidates": [{"name": "heads", "value": "607,979", "unit": "employees", "basis": "other",
                               "source": 2}], "missing": []},
        compose={"answer": "TCS had 607,979 employees [S2].", "not_found": False})
    result = Agent(tools, llm, REPORTS).answer("What was TCS's headcount at March 31, 2025?")
    assert llm.seen == ["plan", "extract", "retry", "compose"]
    assert result["value"] == 607979 and any(s["step"] == "get_table" for s in result["steps"])


def test_bad_expression_is_skipped_not_evaluated():
    tools = FakeTools({("TCS", "FY25"): [passage("p", "TCS", "FY25", 1, "1")]})
    llm = ScriptedLLM(
        plan={"answerable": True, "final": "x", "variables": [
            {"name": "a", "company": "TCS", "period": "FY25", "metric": "m", "basis": None, "query": "q"}],
            "calculations": [{"name": "x", "expression": "__import__('os').getcwd()", "unit": None}]},
        extract={"candidates": [{"name": "a", "value": 1, "unit": None, "basis": "other", "source": 1}],
                 "missing": []},
        compose={"answer": "", "not_found": True})
    result = Agent(tools, llm, REPORTS).answer("q")
    calc = next(s for s in result["steps"] if s["step"] == "calculate")
    assert "error" in calc and result["answer"] == NOT_FOUND


@pytest.mark.parametrize("raw, expected", [("2,55,324", 255324.0), ("(2,628)", -2628.0), ("13.3%", 13.3),
                                           ("K Krithivasan", "K Krithivasan"), (12.5, 12.5)])
def test_number(raw, expected):
    assert number(raw) == expected


def test_rank_results():
    from agent.agent import rank_results
    results = {"inf": {"value": 6.0649, "unit": "%"}, "tcs": {"value": 5.9906, "unit": "%"},
               "wip": {"value": -0.7485, "unit": "%"}}
    assert rank_results(results) == "inf 6.065 % > tcs 5.991 % > wip -0.7485 %"
    assert rank_results({"a": {"value": 1, "unit": "%"}, "b": {"value": 2, "unit": "INR"}}) == ""


def test_on_step_sees_each_step_as_it_happens():
    tools = FakeTools({("Wipro", "FY25"): [passage("p273", "Wipro", "FY25", 273, "287")],
                       ("Wipro", "FY24"): [passage("p248", "Wipro", "FY24", 248, "258")]})
    llm = ScriptedLLM(
        plan=PLAN_Q27,
        extract={"candidates": [
            {"name": "eps_25", "value": 12.56, "unit": "INR", "basis": "consolidated", "source": 1},
            {"name": "eps_24", "value": 10.44, "unit": "INR", "basis": "consolidated", "source": 2}],
            "missing": []},
        compose={"answer": "EPS rose 20.31% [S1].", "not_found": False})
    seen = []
    result = Agent(tools, llm, REPORTS).answer(Q27, on_step=lambda step: seen.append(step["step"]))
    assert seen == [s["step"] for s in result["steps"]]
    assert seen[0] == "plan" and "retrieve" in seen and seen[-1] == "compose"
    assert json.loads(json.dumps(result["steps"]))  # still a plain JSON list
