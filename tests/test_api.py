"""API with the fake agent (real agent code, canned LLM and passages) and stubs: no models, no network."""
import json

import pytest
from fastapi.testclient import TestClient

import api.fake
from api.app import answer_parts, create_app, split_notes
from llm.client import RateLimitExhausted

REPORTS = {(c, fy) for c in ("Infosys", "TCS", "Wipro") for fy in ("FY24", "FY25")}


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(api.fake, "DELAY_S", 0)


def events(response):
    return [json.loads(line) for line in response.text.splitlines()]


def test_reports_and_mode():
    client = TestClient(create_app(reports=REPORTS, mode="fake"))
    body = client.get("/api/reports").json()
    assert body["mode"] == "fake" and len(body["reports"]) == 6
    assert {"company": "TCS", "fiscal_year": "FY25", "pdf": "/api/pdf/TCS/FY25"} in body["reports"]


def test_ask_streams_steps_then_answer_with_linked_citations():
    client = TestClient(create_app(reports=REPORTS, mode="fake"))
    evs = events(client.post("/api/ask", json={"question": "How did Wipro's EPS change?"}))
    kinds = [e["type"] for e in evs]
    assert kinds[-1] == "answer" and set(kinds[:-1]) == {"step"}
    assert [e["step"]["step"] for e in evs[:-1]][0] == "plan"
    answer = evs[-1]["answer"]
    assert answer["not_found"] is False and round(answer["value"], 2) == 20.31
    cite = answer["citations"][0]
    assert cite["label"] == "Wipro FY25, p. 287" and cite["url"] == "/api/pdf/Wipro/FY25#page=273"
    assert {"cite": [0]} in answer["parts"]
    assert answer["sources"][0] == {"company": "Wipro", "fiscal_year": "FY25", "printed_page": "287", "pdf_page": 273,
                                    "label": "Wipro FY25, p. 287", "url": "/api/pdf/Wipro/FY25#page=273"}
    assert answer["notes"] and "restated" in json.dumps(answer["notes"])


def test_ask_rejects_unknown_or_empty_report_choice():
    client = TestClient(create_app(reports=REPORTS, mode="fake"))
    assert client.post("/api/ask", json={"question": "Revenue?", "reports": []}).status_code == 400
    bad = {"question": "Revenue?", "reports": [{"company": "Acme", "fiscal_year": "FY25"}]}
    assert client.post("/api/ask", json=bad).status_code == 400
    assert client.post("/api/ask", json={"question": ""}).status_code == 422


def test_chosen_reports_reach_the_agent():
    seen = {}

    class Stub:
        def answer(self, question, on_step=None):
            return {"answer": "Not found in the reports", "citations": [], "not_found": True}

    def factory(reports):
        seen["reports"] = reports
        return Stub()

    client = TestClient(create_app(factory, reports=REPORTS, mode="live"))
    evs = events(client.post("/api/ask", json={"question": "TCS revenue?",
                                               "reports": [{"company": "TCS", "fiscal_year": "FY25"}]}))
    assert seen["reports"] == {("TCS", "FY25")} and evs[-1]["answer"]["not_found"] is True


def test_quota_exhausted_becomes_an_error_event():
    class Broke:
        def answer(self, question, on_step=None):
            raise RateLimitExhausted("all providers rate-limited", None)

    client = TestClient(create_app(lambda reports: Broke(), reports=REPORTS, mode="live"))
    evs = events(client.post("/api/ask", json={"question": "TCS revenue?"}))
    assert evs == [{"type": "error", "message": "The free LLM quota is used up for now. Try again later."}]


def test_pdf_only_serves_known_reports(tmp_path, monkeypatch):
    monkeypatch.setattr("api.app.RAW_DIR", tmp_path)
    (tmp_path / "tcs_FY25.pdf").write_bytes(b"%PDF-1.4 demo")
    client = TestClient(create_app(reports=REPORTS, mode="fake"))
    response = client.get("/api/pdf/TCS/FY25")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert client.get("/api/pdf/TCS/FY24").status_code == 404   # known but file missing
    assert client.get("/api/pdf/..%2F..%2Fsecrets/FY25").status_code == 404


def test_answer_parts_links_only_known_labels():
    cites = [{"label": "TCS FY25, p. 179"}, {"label": "TCS FY24, p. 201"}]
    parts = answer_parts("Margin rose [TCS FY25, p. 179; TCS FY24, p. 201] (see [note]).", cites)
    assert parts == [{"text": "Margin rose "}, {"cite": [0, 1]}, {"text": " (see [note])."}]


def test_split_notes():
    assert split_notes("EPS rose 20%. Note: FY24 was restated. Note: standalone was 9.") == (
        "EPS rose 20%.", ["FY24 was restated.", "standalone was 9."])


def test_info_reads_eval_files_and_notices_the_agent_result_appearing(tmp_path, monkeypatch):
    rows = [{"type": "lookup", "correct": True, "model": "m"}, {"type": "lookup", "correct": False, "model": "m"},
            {"type": "not_found", "correct": True, "model": "m"}]
    (tmp_path / "answer_results.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "questions.json").write_text(json.dumps({"questions": [
        {"id": "q13", "question": "TCS growth?"}, {"id": "q27", "question": "Wipro EPS?"}]}), encoding="utf-8")
    monkeypatch.setattr("api.app.EVAL_DIR", tmp_path)
    monkeypatch.setattr("api.app.corpus_stats", lambda _: {"reports": 6, "pages": 2399, "chunks": 1, "passages": 2})
    client = TestClient(create_app(reports=REPORTS, mode="fake"))

    body = client.get("/api/info").json()
    assert body["stats"]["pages"] == 2399
    assert body["eval"]["answer"] == {"correct": 2, "total": 3, "model": "m", "by_type": {
        "lookup": {"correct": 1, "total": 2}, "not_found": {"correct": 1, "total": 1}}}
    assert body["eval"]["agent"] is None                       # run not finished
    assert body["examples"] == [{"id": "q27", "question": "Wipro EPS?"}, {"id": "q13", "question": "TCS growth?"}]

    (tmp_path / "agent_results.json").write_text(json.dumps(rows[:1]), encoding="utf-8")
    assert client.get("/api/info").json()["eval"]["agent"]["correct"] == 1   # no restart needed


def test_examples_exist_in_the_main_question_set():
    from api.app import EXAMPLE_IDS, example_questions
    assert [e["id"] for e in example_questions()] == list(EXAMPLE_IDS)


def test_offline_cache_miss_gets_a_plain_message():
    from api.app import OFFLINE_MISS
    from llm.client import LLMError

    class Miss:
        def answer(self, question, on_step=None):
            raise LLMError(f"groq HTTP 403: {OFFLINE_MISS}")

    client = TestClient(create_app(lambda reports: Miss(), reports=REPORTS, mode="offline"))
    evs = events(client.post("/api/ask", json={"question": "Something new?"}))
    assert evs[0]["type"] == "error" and evs[0]["message"].startswith("Offline mode: this question's answer isn't cached")


def test_models_warm_up_at_start_and_questions_wait_for_them():
    import threading
    import time

    release, calls = threading.Event(), []

    class SlowTools:
        def retrieve(self, query, company, fy, top_k=None):
            calls.append(query)
            release.wait(5)  # "loading the models"
            return []

    class Agent:
        tools = SlowTools()

        def answer(self, question, on_step=None):
            return {"answer": "Not found in the reports", "citations": [], "not_found": True}

    app = create_app(lambda reports: Agent(), reports=REPORTS, mode="live", warm_up=True)
    with TestClient(app) as client:  # the context manager runs start-up
        assert client.get("/api/status").json()["ready"] is False
        answers = []
        asker = threading.Thread(target=lambda: answers.append(client.post("/api/ask", json={"question": "TCS revenue?"})))
        asker.start()
        time.sleep(0.3)
        assert not answers  # the question waits for the models
        release.set()
        asker.join(5)
        status = client.get("/api/status").json()
        assert status["ready"] is True and status["error"] is None and status["seconds"] is not None
        assert events(answers[0])[-1]["answer"]["not_found"] is True
        assert calls == ["warm up"]  # loaded once, at start-up


def test_failed_warm_up_is_reported():
    class Broken:
        class tools:
            @staticmethod
            def retrieve(*args, **kwargs):
                raise OSError("model files missing")

    with TestClient(create_app(lambda reports: Broken(), reports=REPORTS, mode="live", warm_up=True)) as client:
        for _ in range(50):
            status = client.get("/api/status").json()
            if status["error"]:
                break
            __import__("time").sleep(0.05)
        assert status == {"ready": False, "error": "OSError: model files missing", "seconds": None, "mode": "live"}
        evs = events(client.post("/api/ask", json={"question": "TCS revenue?"}))
        assert "failed to load" in evs[0]["message"]


def test_fake_mode_is_ready_at_once():
    assert TestClient(create_app(reports=REPORTS, mode="fake")).get("/api/status").json()["ready"] is True
