# AnnualLens: AI analyst for Indian company annual reports

## What this project is
An agentic RAG system that answers questions about Indian company annual reports.
It handles text, tables and footnotes, does calculations with tools instead of
guessing, compares across companies and years, and cites the exact page for
every number.

Scope: 3 companies x 2 years = 6 reports: Infosys, TCS and Wipro, FY24 and FY25.
(Reduced from 4 companies x 4 years: Docling takes ~20 s/page on this laptop's CPU,
so a full report takes 1.5 to 2 hours to parse. Three IT peers keep cross-company
comparisons like-for-like.) PDFs go in data/raw/ named like infosys_FY24.pdf.

Example questions it must answer:
- "How did TCS's operating margin change from FY24 to FY25?"
- "Compare employee attrition at Infosys and Wipro in FY24."
- "Which risk factors did Wipro add in FY25 that weren't in FY24?"

Goal: a portfolio project for AI engineer roles. Measured results matter more
than features.

## Tech stack
- Python 3.11+, FastAPI backend
- PDF parsing: Docling (fallback: pdfplumber for tables)
- Embeddings: BAAI/bge-small-en-v1.5 (local)
- Vector store: Qdrant (local, Docker) or Chroma
- Keyword search: rank_bm25
- Reranker: BAAI/bge-reranker-base
- LLM: free tiers only, no paid APIs, behind one interface (llm/) so it can be swapped:
  Groq openai/gpt-oss-120b as the main provider, Gemini Flash (gemini-3.8-flash) as the
  fallback when Groq rate-limits. (Llama 3.3 70B, the first choice, is no longer on Groq.)
  Responses are cached on disk. Reported eval runs use one provider end to end, with no
  fallback; the interactive CLI may fall back.
- Agent: hand-written plan-and-execute pipeline (LangGraph considered; rejected for the
  free-tier request budget, see DECISIONS 46)
- Frontend: React + Tailwind (Streamlit is acceptable for a first version)
- Tests: pytest

## Folder structure
```
annuallens/
  data/raw/            # downloaded annual report PDFs (gitignored)
  data/processed/      # parsed chunks + tables as JSON
  data/cache/docling/  # raw Docling output, so re-chunking needs no re-parse (gitignored)
  ingest/              # parsing, chunking, metadata
  retrieval/           # bm25, vector, hybrid, reranker
  llm/                 # one LLM client: Groq + Gemini, retries, disk cache
  answer/              # answer generation with citations (Phase 3)
  data/cache/llm/      # cached LLM responses (gitignored)
  agent/               # LangGraph graph, tools (calculator, table lookup)
  api/                 # FastAPI app
  eval/                # question set, eval runner, results
  frontend/            # React app
  tests/
  DECISIONS.md         # log of design choices and why
```

## Build phases (do ONE phase at a time, stop and let me test before the next)

### Phase 1: Ingestion
- Parse each PDF into text chunks and tables, keeping the page number for both.
- Store tables as structured data (rows/columns), plus a text summary of each
  table for embedding.
- Metadata on every chunk: company, fiscal_year, section (e.g. "Risk factors",
  "Balance sheet"), document_part (running page header), pdf_page (position in
  the file), printed_page (number printed on the page, "42-43" for spreads, null
  if none found), type (text/table).
- Chunk text by section headings, not fixed size; record the chunk size used.

### Phase 2: Retrieval
- BM25 + vector search, merged with reciprocal rank fusion.
- Metadata filters for company and year.
- Cross-encoder reranker over the top 30, keep the top 5 to 8.
- Each retrieval mode switchable by a config flag (needed for evaluation).

### Phase 3: Answer generation with citations
- Every factual claim cites (company, year, page): show printed_page, fall back
  to "PDF p. N" when it is null; links open the PDF at pdf_page.
- If retrieval finds nothing relevant, answer "Not found in the reports"
  instead of guessing.

### Phase 4: Agent
- LangGraph agent that breaks comparison questions into sub-lookups.
- Tools: retrieve(query, filters), get_table(id), calculate(expression) (safe
  Python math only, no eval of arbitrary code).
- All arithmetic goes through the calculate tool, never the LLM.

### Phase 5: Evaluation (most important)
- eval/questions.json: ~100 questions with verified answers and source pages
  (each source records both pdf_page and printed_page), split into 4 types:
  lookup, calculation, cross-year, cross-company.
- Numeric answers count as correct within 1% tolerance; text answers judged by
  an LLM grader with a fixed rubric.
- Also measure retrieval hit rate (was the correct page retrieved?) and latency.
- Run every config (basic RAG, + table parsing, + hybrid, + reranker,
  + agent) and write a results table to eval/results.md.

### Phase 6: Frontend and polish
- Upload or select reports, ask questions, show the answer with clickable
  page citations and the agent's steps.
- README: problem, architecture diagram, results table at the top, setup
  steps, demo video link.

## Rules for Claude Code
- Explain non-obvious design choices briefly, and add each one to DECISIONS.md
  (what was chosen, alternatives, why). I need to defend these in interviews.
- Keep code simple and readable; no unnecessary abstractions.
- Write a small test for each module.
- Never hardcode API keys; read them from a .env file (gitignored).
- Commit messages must not include co-author trailers (no "Co-Authored-By:" lines).
- Don't move to the next phase until I say so.
