"""FastAPI backend for the frontend.

    uvicorn api.app:app --port 8000                       # live: Groq, falling back to Gemini
    set ANNUALLENS_LLM=offline & uvicorn api.app:app      # cached answers only, no network
    set ANNUALLENS_LLM=fake & uvicorn api.app:app         # canned demo, no models, no network

Endpoints
  GET  /api/status               {ready, error, seconds}: the models load in the background at
                                 start-up (~25 s), so the first question doesn't wait for them
  GET  /api/reports              the reports the agent can search, and the LLM mode
  GET  /api/info                 corpus stats, eval accuracy (read from eval/*_results.json
                                 whenever they change), example questions from eval/questions.json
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
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from answer.citations import citation
from answer.query import available_reports
from llm.client import LLMError, RateLimitExhausted

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
EVAL_DIR = ROOT / "eval"
MODES = ("live", "offline", "fake")
OFFLINE_MISS = "offline mode: this answer is not in the cache"
# Main-set questions the agent answers correctly; their text is read from eval/questions.json,
# so it matches the eval's exactly and offline mode finds the cached answers.
EXAMPLE_IDS = ("q27", "q56", "q13")
# Only the main set's results: the held-out set is never read here.
EVAL_FILES = {"answer": "answer_results.json", "agent": "agent_results.json"}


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
    sources = [{**citation({"metadata": s}), "url": pdf_url(s["company"], s["fiscal_year"], s["pdf_page"])}
               for s in result.get("sources", [])]
    return {"answer": result["answer"], "parts": answer_parts(main, citations),
            "notes": [answer_parts(n, citations) for n in notes], "citations": citations, "sources": sources,
            "not_found": result["not_found"], "reason": result.get("reason") or "",
            "value": result.get("value"), "unit": result.get("unit"),
            "llm_calls": result.get("llm_calls", 0), "provider": result.get("provider"),
            "model": result.get("model"), "cached": result.get("cached"),
            "retrieval_s": result.get("retrieval_s"), "llm_s": result.get("llm_s")}


def corpus_stats(processed_dir: Path = PROCESSED_DIR) -> dict:
    """Pages from the parsed reports; passages = documents in the search index (large tables
    are split into row groups, so there are more passages than chunks)."""
    from retrieval.documents import load_documents  # no models; ~0.5 s

    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(processed_dir.glob("*_FY*.json"))]
    return {"reports": len(records), "pages": sum(r["num_pages"] for r in records),
            "chunks": sum(len(r["chunks"]) for r in records),
            "passages": len(load_documents(processed_dir)) if records else 0}


def eval_summary(path: Path) -> dict | None:
    """Accuracy from an eval result file, or None while it doesn't exist (run unfinished)."""
    if not path.is_file():
        return None
    rows = json.loads(path.read_text(encoding="utf-8"))
    by_type: dict[str, list[int]] = {}
    for r in rows:
        by_type.setdefault(r["type"], [0, 0])
        by_type[r["type"]][0] += bool(r["correct"])
        by_type[r["type"]][1] += 1
    model = next((r["model"] for r in rows if r.get("model")), None)
    return {"correct": sum(bool(r["correct"]) for r in rows), "total": len(rows), "model": model,
            "by_type": {t: {"correct": c, "total": n} for t, (c, n) in by_type.items()}}


def example_questions(path: Path = EVAL_DIR / "questions.json") -> list[dict]:
    questions = {q["id"]: q for q in json.loads(path.read_text(encoding="utf-8"))["questions"]}
    return [{"id": i, "question": questions[i]["question"]} for i in EXAMPLE_IDS if i in questions]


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
        # (The dummy key must not be a word of the message: the client redacts the key from errors.)
        refuse = httpx.MockTransport(lambda request: httpx.Response(403, text=OFFLINE_MISS))
        llm = LLM(providers=("groq",), transport=refuse, env={"GROQ_API_KEY": "dummy-key-never-sent"})
    else:
        llm = LLM()  # interactive use may fall back from Groq to Gemini (project rules)
    tools = Tools()
    return lambda reports: Agent(tools, llm, reports)


def create_app(agent_factory=None, reports: set | None = None, mode: str | None = None,
               warm_up: bool | None = None) -> FastAPI:
    """warm_up: load the models at start-up. Default: yes for the real agent; no for fake mode
    and for an injected agent_factory (tests)."""
    mode = mode or os.environ.get("ANNUALLENS_LLM", "live")
    if mode not in MODES:
        raise ValueError(f"ANNUALLENS_LLM must be one of {MODES}, got {mode!r}")
    known = reports if reports is not None else available_reports()
    if warm_up is None:
        warm_up = agent_factory is None and mode != "fake"
    state = {"factory": agent_factory, "error": None, "seconds": None, "started": False}
    ready = threading.Event()  # set when the models are loaded (or loading failed)
    if not warm_up:
        ready.set()
    lock = threading.Lock()  # one question at a time: shared models, and one free-tier quota
    start_lock = threading.Lock()

    def factory():
        if state["factory"] is None:
            state["factory"] = default_agent_factory(mode)
        return state["factory"]

    def load_models():
        """Build the agent and run one retrieval, which loads the embedder and the reranker
        (the eval warms up the same way)."""
        started = time.perf_counter()
        try:
            agent = factory()(known)
            company, fy = sorted(known)[0]
            agent.tools.retrieve("warm up", company, fy)
            state["seconds"] = round(time.perf_counter() - started, 1)
        except Exception as error:
            state["error"] = f"{type(error).__name__}: {error}"
        finally:
            ready.set()

    def start_warm_up():
        with start_lock:
            if not ready.is_set() and not state["started"]:
                state["started"] = True
                threading.Thread(target=load_models, daemon=True).start()

    @asynccontextmanager
    async def lifespan(app):
        start_warm_up()  # in the background: the server answers /api/status meanwhile
        yield

    app = FastAPI(title="AnnualLens", lifespan=lifespan)

    @app.get("/api/status")
    def status():
        return {"ready": ready.is_set() and not state["error"], "error": state["error"],
                "seconds": state["seconds"], "mode": mode}

    @app.get("/api/reports")
    def list_reports():
        return {"mode": mode,
                "reports": [{"company": c, "fiscal_year": fy, "pdf": pdf_url(c, fy)} for c, fy in sorted(known)]}

    cache: dict = {}

    @app.get("/api/info")
    def info():
        if "stats" not in cache:
            cache["stats"] = corpus_stats(PROCESSED_DIR)
            cache["examples"] = example_questions(EVAL_DIR / "questions.json")
        evals = {}
        for system, name in EVAL_FILES.items():
            path = EVAL_DIR / name
            stamp = path.stat().st_mtime if path.is_file() else None
            if cache.get(system, (0, None))[0] != stamp:  # re-read when the file appears or changes
                cache[system] = (stamp, eval_summary(path))
            evals[system] = cache[system][1]
        return {"stats": cache["stats"], "eval": evals, "examples": cache["examples"]}

    @app.post("/api/ask")
    def ask(request: AskRequest):
        chosen = known if request.reports is None else {(r.company, r.fiscal_year) for r in request.reports}
        if not chosen or not chosen <= known:
            raise HTTPException(400, "choose at least one of the available reports")
        events: queue.Queue = queue.Queue()

        start_warm_up()  # no-op unless the server skipped start-up (e.g. a test client)

        def work():
            ready.wait()  # a question asked during start-up waits for the models instead of loading them again
            with lock:
                try:
                    if state["error"]:
                        raise RuntimeError(f"the models failed to load: {state['error']}")
                    agent = factory()(chosen)
                    result = agent.answer(request.question.strip(),
                                          on_step=lambda step: events.put({"type": "step", "step": step}))
                    events.put({"type": "answer", "answer": present(result)})
                except RateLimitExhausted:
                    events.put({"type": "error", "message": "The free LLM quota is used up for now. Try again later."})
                except LLMError as error:
                    message = (f"Offline mode: this question's answer isn't cached yet, and offline mode makes no "
                               f"LLM requests. Try one of the example questions." if OFFLINE_MISS in str(error)
                               else f"LLM error: {error}")
                    events.put({"type": "error", "message": message})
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
