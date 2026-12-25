"""ANNUALLENS_LLM=fake: the real agent code with canned passages and canned LLM replies, so
the frontend can be developed with no models loaded and no LLM requests. Whatever is asked,
it answers one demo question (Wipro's EPS change); the figures, passages and pages are made
up, and the frontend shows a banner saying so.
"""
import json
import os
import time

from agent.agent import Agent
from llm.client import Reply

# Per tool and LLM call, so the streamed steps can be seen arriving; 0 for screenshots.
DELAY_S = float(os.environ.get("ANNUALLENS_FAKE_DELAY", "0.6"))


def _passage(id_, company, fy, page, printed, text):
    return {"id": id_, "text": text, "score": 1.0,
            "metadata": {"company": company, "fiscal_year": fy, "pdf_page": page, "printed_page": printed,
                         "section": "Consolidated statement of profit and loss", "table_id": ""}}


PASSAGES = {
    ("Wipro", "FY25"): [_passage("demo_wipro_fy25", "Wipro", "FY25", 273, "287",
                                 "Earnings per equity share (consolidated) - Basic: 12.56 (FY25), 10.44 (FY24, restated "
                                 "for the bonus issue)")],
    ("Wipro", "FY24"): [_passage("demo_wipro_fy24", "Wipro", "FY24", 248, "258",
                                 "Earnings per equity share (consolidated) - Basic: 20.89 (FY24)")],
}

REPLIES = {
    "plan": {"answerable": True, "final": "eps_change",
             "variables": [{"name": "eps_25", "company": "Wipro", "period": "FY25", "metric": "basic EPS",
                            "basis": "consolidated", "query": "Wipro consolidated basic EPS FY25"},
                           {"name": "eps_24", "company": "Wipro", "period": "FY24", "metric": "basic EPS",
                            "basis": "consolidated", "query": "Wipro consolidated basic EPS FY24"}],
             "calculations": [{"name": "eps_change", "expression": "pct_change(eps_25, eps_24)", "unit": "%"}]},
    "extract": {"candidates": [
        {"name": "eps_25", "value": 12.56, "unit": "INR", "basis": "consolidated", "source": 1},
        {"name": "eps_24", "value": 10.44, "unit": "INR", "basis": "consolidated", "source": 1},
        {"name": "eps_24", "value": 20.89, "unit": "INR", "basis": "consolidated", "source": 2}], "missing": []},
    "compose": {"answer": "Wipro's consolidated basic EPS rose 20.31%, from INR 10.44 in FY24 to INR 12.56 in FY25 "
                          "[S1]. (Demo answer: fake LLM, made-up figures.)", "not_found": False},
}


class FakeTools:
    def retrieve(self, query, company, fy, top_k=None):
        time.sleep(DELAY_S)
        return PASSAGES.get((company, fy), [])[:top_k]

    def get_table(self, table_id):
        return []


class FakeLLM:
    def complete(self, messages, **kwargs):
        time.sleep(DELAY_S)
        system = messages[0]["content"]
        step = "plan" if system.startswith("You plan") else "compose" if system.startswith("You write") else "extract"
        return Reply(text=json.dumps(REPLIES[step]), provider="fake", model="fake")


def fake_agent(reports: set) -> Agent:
    return Agent(FakeTools(), FakeLLM(), reports | set(PASSAGES))
