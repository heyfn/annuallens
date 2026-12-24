"""Answer eval scoring: numeric tolerance and unit scales, refusals, text grading, source hits."""
import json

from eval.answer_eval import grade, numeric_correct, source_hits
from llm.client import Reply


def test_numeric_within_one_percent():
    assert numeric_correct(255324, "INR crore", 255324, "INR crore")[0]
    assert numeric_correct(6.6, "%", 6.65, "%")[0]
    assert not numeric_correct(6.6, "%", 6.7, "%")[0]       # 1.5% off
    assert not numeric_correct(-708, "employees", 708, "employees")[0]  # the sign counts


def test_currency_scales_are_converted():
    assert numeric_correct(255324, "INR crore", 2553240, "INR million")[0]
    assert numeric_correct(42.0, "INR lakh", 0.42, "INR crore")[0]
    assert numeric_correct(5.4, "USD billion", 5400, "USD million")[0]
    assert numeric_correct(42.0, "INR lakh", 4199550, "INR per employee")[0]   # no scale word = rupees
    assert not numeric_correct(134.19, "INR", 134.19, "INR crore")[0]         # a real scale mismatch


def test_missing_value_is_wrong():
    assert numeric_correct(134.19, "INR", None, None) == (False, "no value given")


class FakeGrader:
    def __init__(self, verdict):
        self.verdict, self.calls = verdict, 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        return Reply(text=json.dumps({"verdict": self.verdict, "reason": "r"}), provider="qwen", model="q")


def result(**kw):
    base = {"not_found": False, "value": None, "unit": None, "answer": "x", "citations": [],
            "sources": [], "reason": ""}
    return {**base, **kw}


def test_refusals():
    nf = {"type": "not_found", "answer": "Not found in the reports", "unit": "text"}
    assert grade(nf, result(not_found=True), FakeGrader("correct"))["correct"]
    assert not grade(nf, result(value=1.0), FakeGrader("correct"))["correct"]
    lookup = {"type": "lookup", "answer": 134.19, "unit": "INR", "question": "q"}
    grader = FakeGrader("correct")
    graded = grade(lookup, result(not_found=True), grader)
    assert not graded["correct"] and graded["why"].startswith("false refusal")


def test_text_answers_go_to_the_grader():
    q = {"type": "lookup", "answer": "K Krithivasan", "unit": "text", "question": "Who?"}
    grader = FakeGrader("correct")
    assert grade(q, result(answer="K Krithivasan [TCS FY25, p. 9]"), grader)["correct"]
    assert grader.calls == 1
    assert not grade(q, result(answer="Someone"), FakeGrader("incorrect"))["correct"]


def test_source_hits():
    q = {"sources": [{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 182},
                     {"company": "TCS", "fiscal_year": "FY25", "pdf_page": 96}]}
    r = result(citations=[{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 182}],
               sources=[{"company": "TCS", "fiscal_year": "FY25", "pdf_page": 182},
                        {"company": "TCS", "fiscal_year": "FY25", "pdf_page": 96}])
    assert source_hits(q, r) == {"cited": 0.5, "in_prompt": 1.0}
    assert source_hits({"sources": []}, r) == {"cited": None, "in_prompt": None}


def test_output_paths_and_comparison():
    from eval.answer_eval import QUESTIONS, compare, output_paths
    assert output_paths(QUESTIONS, "agent")[0].name == "agent_results.md"
    assert output_paths(QUESTIONS.parent / "heldout.json", "answer")[1].name == "heldout_answer_results.json"
    row = {"id": "q1", "type": "lookup", "expected": 1.0, "correct": False, "not_found": True, "in_prompt": 0.0,
           "cited": 0.0, "llm_calls": 1, "retrieval_s": 1.0, "llm_s": 0.5, "why": "false refusal"}
    text = compare([row], [{**row, "correct": True, "not_found": False, "llm_calls": 3, "why": "got 1 vs 1"}], "T")
    assert "| **Overall** | **0/1 (0%)** | **1/1 (100%)** |" in text and "| q1 lookup | no | yes |" in text
