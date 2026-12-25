"""FastAPI backend for the frontend.

    uvicorn api.app:app --port 8000                       # live: Groq, falling back to Gemini
    set ANNUALLENS_LLM=offline & uvicorn api.app:app      # cached answers only, no network
    set ANNUALLENS_LLM=fake & uvicorn api.app:app         # canned demo, no models, no network

Endpoints
  GET  /api/reports              the reports the agent can search, and the LLM mode
  POST /api/ask                  {question, reports?} -> NDJSON stream, one event per line:
                                 {"type": "step", "step": {...}} as the agent works, then
                                 {"type": "answer", "answer": {...}} or {"type": "error", "message"}
  GET  /api/pdf/{company}/{fy}   the report PDF; citation links add #page=<pdf_page>

Steps are streamed because one question takes 2-4 LLM calls (5-30 s); showing the plan and
retrievals as they happen beats a spinner (DECISIONS 50).
"""
import json
import os
import queue
import re
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from answer.citations import citation
from answer.query import available_reports
from llm.client import LLMError, RateLimitExhausted

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
MODES = ("live", "offline", "fake")


class ReportRef(BaseModel):
    company: str
    fiscal_year: str


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    reports: list[ReportRef] | None = None  # None: all reports


def pdf_path(company: str, fy: str) -> Path:
    return RAW_DIR / f"{company.lower()}_{fy}.pdf"


def pdf_url(company: str, fy: str, page: int | None = None) -> str:
    return f"/api/pdf/{company}/{fy}" + (f"#page={page}" if page else "")


def split_notes(text: str) -> tuple[str, list[str]]:
    """The agent appends restated / standalone-vs-consolidated notes as "Note: ..." sentences
    (agent.add_notes); the frontend shows them apart from the answer."""
    main, *notes = re.split(r"\s+Note: ", text)
    return main.strip(), [n.strip() for n in notes]


def answer_parts(text: str, citations: list[dict]) -> list[dict]:
    """Answer text -> [{"text": ...}, {"cite": [0, 2]}, ...], where a cite part lists indices
    into `citations`. The agent writes citations as "[TCS FY25, p. 179; TCS FY24, p. 201]"
    (answer.citations.resolve); a bracket holding anything else stays text."""
    index = {c["label"]: i for i, c in enumerate(citations)}
    parts, last = [], 0
    for m in re.finditer(r"\[([^\[\]]+)\]", text):
        labels = [s.strip() for s in m.group(1).split(";")]
        if not all(label in index for label in labels):
            continue
        if m.start() > last:
            parts.append({"text": text[last:m.start()]})
        parts.append({"cite": [index[label] for label in labels]})
        last = m.end()
    if last < len(text):
        parts.append({"text": text[last:]})
    return parts


def present(result: dict) -> dict:
    """The agent's result, shaped for the frontend."""
    citations = [{**c, "url": pdf_url(c["company"], c["fiscal_year"], c["pdf_page"])} for c in result["citations"]]
    main, notes = split_notes(result["answer"])
    # Steps name passages S1, S2, ... in this order; the frontend shows their pages instead.
    sources = [{"label": citation({"metadata": s})["label"],
                "url": pdf_url(s["company"], s["fiscal_year"], s["pdf_page"])} for s in result.get("sources", [])]
    return {"answer": result["answer"], "parts": answer_parts(main, citations),
            "notes": [answer_parts(n, citations) for n in notes], "citations": citations, "sources": sources,
            "not_found": result["not_found"], "reason": result.get("reason") or "",
            "value": result.get("value"), "unit": result.get("unit"),
            "llm_calls": result.get("llm_calls", 0), "provider": result.get("provider"),
            "model": result.get("model"), "cached": result.get("cached"),
            "retrieval_s": result.get("retrieval_s"), "llm_s": result.get("llm_s")}


def default_agent_factory(mode: str):
    """reports -> agent. The models load once; each request gets a cheap Agent limited to the
    reports the user picked."""
    if mode == "fake":
        from api.fake import fake_agent
        return lambda reports: fake_agent(reports)

    import httpx

    from agent.agent import Agent
    from agent.tools import Tools
    from llm.client import LLM

    if mode == "offline":
        # Groq only, so the cache keys match the eval's; every network call is refused.
        refuse = httpx.MockTransport(lambda request: httpx.Response(
            403, text="offline mode: this answer is not in the cache"))
        llm = LLM(providers=("groq",), transport=refuse, env={"GROQ_API_KEY": "offline"})
    else:
        llm = LLM()  # interactive use may fall back from Groq to Gemini (CLAUDE.md)
    tools = Tools()
    return lambda reports: Agent(tools, llm, reports)


def create_app(agent_factory=None, reports: set | None = None, mode: str | None = None) -> FastAPI:
    mode = mode or os.environ.get("ANNUALLENS_LLM", "live")
    if mode not in MODES:
        raise ValueError(f"ANNUALLENS_LLM must be one of {MODES}, got {mode!r}")
    known = reports if reports is not None else available_reports()
    state = {"factory": agent_factory}
    lock = threading.Lock()  # one question at a time: shared models, and one free-tier quota

    def factory():
        if state["factory"] is None:
            state["factory"] = default_agent_factory(mode)
        return state["factory"]

    app = FastAPI(title="AnnualLens")

    @app.get("/api/reports")
    def list_reports():
        return {"mode": mode,
                "reports": [{"company": c, "fiscal_year": fy, "pdf": pdf_url(c, fy)} for c, fy in sorted(known)]}

    @app.post("/api/ask")
    def ask(request: AskRequest):
        chosen = known if request.reports is None else {(r.company, r.fiscal_year) for r in request.reports}
        if not chosen or not chosen <= known:
            raise HTTPException(400, "choose at least one of the available reports")
        events: queue.Queue = queue.Queue()

        def work():
            with lock:
                try:
                    agent = factory()(chosen)
                    result = agent.answer(request.question.strip(),
                                          on_step=lambda step: events.put({"type": "step", "step": step}))
                    events.put({"type": "answer", "answer": present(result)})
                except RateLimitExhausted:
                    events.put({"type": "error", "message": "The free LLM quota is used up for now. Try again later."})
                except LLMError as error:
                    events.put({"type": "error", "message": f"LLM error: {error}"})
                except Exception as error:  # shown to the user rather than a broken stream
                    events.put({"type": "error", "message": f"{type(error).__name__}: {error}"})
                finally:
                    events.put(None)

        threading.Thread(target=work, daemon=True).start()

        def stream():
            while (event := events.get()) is not None:
                yield json.dumps(event, ensure_ascii=False, default=str) + "\n"

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/api/pdf/{company}/{fy}")
    def pdf(company: str, fy: str):
        # Only the known reports are served, so the path can't point anywhere else.
        if (company, fy) not in known or not pdf_path(company, fy).is_file():
            raise HTTPException(404, "no such report")
        return FileResponse(pdf_path(company, fy), media_type="application/pdf")  # no filename: shown inline

    return app


app = create_app()
