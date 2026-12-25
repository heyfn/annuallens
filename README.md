# AnnualLens

**An agentic RAG analyst for Indian IT company annual reports.** Ask a question in plain
English. AnnualLens finds the figures in the reports, does any arithmetic with a calculator
instead of the LLM, and cites the exact page for every number.

![AnnualLens answering a TCS revenue-growth question: the answer cites TCS FY25 p. 179, and the card below shows the two values found and the calculation (2,55,324 − 2,40,893) / 2,40,893 × 100 = 5.99%](docs/screenshot.png)

Corpus: Infosys, TCS and Wipro, FY24 and FY25. That is 6 integrated annual reports,
2,399 pages and 11,245 indexed passages.

## Results

Evaluated on 61 questions verified against the source PDFs, each with its answer and source pages, in four
types: 32 lookup, 9 calculation, 8 cross-year and 8 cross-company, plus 4 that are not
answerable from the reports.
- Numeric answers count as correct within 1%.
- Text answers are graded by a separate LLM against a fixed rubric.
- Not-found questions count as correct only when the system refuses.
- With 61 questions, one question is 1.6 points.

| System | Overall | Lookup | Calculation | Cross-year | Cross-company | Not found |
|---|---|---|---|---|---|---|
| Basic RAG: hybrid retrieval + reranker, one LLM call | **43/61 (70%)** | 26/32 | 7/9 | 3/8 | 3/8 | 4/4 |
| Agent: plan, retrieve, extract, resolve, calculate, compose | ⏳ *evaluation in progress* | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ |

**Held-out set.** This is a separate question set that was not opened or tuned on during
development. It is run once, at the end, for both systems.

| System | Overall |
|---|---|
| Basic RAG | ⏳ *evaluation in progress* |
| Agent | ⏳ *evaluation in progress* |

> **Placeholder:** the agent and held-out rows will be filled in from
> `eval/agent_results.md`, `eval/phase4_comparison.md` and `eval/heldout_comparison.md` once
> the runs finish. They run on free-tier LLM quotas, so a full run spans several days, resuming
> from a response cache. The web app reads these files at start-up and shows the same numbers.

All LLM results use one model end to end, `openai/gpt-oss-120b` on Groq at temperature 0,
with no fallback during a reported run. Retrieval runs locally on a 2-core laptop CPU
(i3-1005G1).

## The problem

Annual reports are 337–520-page PDFs. The numbers an analyst needs are scattered across
narrative text, financial statements, footnotes and infographics. Three things make them
hard for plain RAG:

- **Numbers live in tables,** often long ones (a 10-year trend table, a 36-row P&L). Chunking
  them like prose loses the row or the column header.
- **The same figure appears in several forms:** standalone or consolidated, as first
  reported or restated in the next year's comparative column, and in crore, lakh or
  million. A plausible but wrong figure is easy to pick.
- **LLMs are unreliable at arithmetic** and will cite pages they never saw.

AnnualLens is built so that every number in an answer can be checked:
- Code computes it, or it is copied from a passage.
- Code verifies that the value is printed in that passage.
- Code attaches the page from the passage's metadata; the model never writes a page number.

## Architecture

```mermaid
flowchart TB
    subgraph Ingestion["Ingestion: once per report"]
        direction TB
        PDF["Annual report PDFs"] --> DOC["Docling parse"]
        DOC --> CHK["Chunk by section"]
        CHK --> QC["Text-quality check"]
        QC --> IDX["BM25 + vector index"]
    end

    subgraph Agent["Agent: per question"]
        direction TB
        Q["User question"] --> PLAN["1 Plan (LLM)"]
        PLAN --> RET["2 Hybrid retrieve + rerank"]
        RET --> EXT["3 Extract values (LLM)"]
        EXT --> RES["4 Resolve basis, restatements"]
        RES --> CALC["5 Safe calculator"]
        CALC --> COMP["6 Compose cited answer"]
    end

    subgraph App["App"]
        direction TB
        API["FastAPI step stream"] --> UI["React UI"]
    end

    LLM["Groq LLM client"]
    IDX --> RET
    LLM -.-> PLAN
    LLM -.-> EXT
    LLM -.-> COMP
    COMP --> API
```

## Screenshots

![Home page: corpus stats, eval accuracy, report filters and example questions](docs/home.png)
*Home page: corpus stats and eval accuracy, report filters by company and year, and example questions.*

![The agent's step timeline for a TCS revenue-growth question](docs/agent-steps.png)
*The agent's steps for one question: plan, three filtered searches, values read from passages, picking values, and the calculation.*

## Pipeline stages

### Ingestion (`ingest/`)
1. **Parse** each PDF with Docling: layout, tables in accurate mode, and the text inside
   pictures. OCR is off, since the reports have text layers. The raw output is cached in
   resumable 25-page batches, so re-chunking never needs a re-parse. A report takes 1.5–2
   hours on this CPU.
2. **Chunk** by section heading, never across a page, with at most 1,500 characters.
   - Every chunk carries company, fiscal year, section, running header, `pdf_page`, and
     `printed_page`, the number printed on the page (`"42-43"` for spreads, null if none).
   - Tables are stored twice: as structured rows and columns, and as a text summary for
     search.
3. **Check text quality:** the share of suspicious characters is computed over all output.
   This catches broken font maps; see the findings below.
4. **Index:** each document gets a context header (company, year, section, units).
   - Long tables are split into row groups of up to 12 rows, each repeating the header.
   - BM25 and `BAAI/bge-small-en-v1.5` embeddings are built over the same text.
   - Chunk ids are content hashes, so an ingestion fix re-embeds only the chunks it changed.

### Retrieval (`retrieval/`)
- BM25 and exact cosine vector search over the top 50 each, merged by reciprocal rank
  fusion (k = 60).
- Company and year metadata filters are applied.
- The cross-encoder `ms-marco-MiniLM-L-6-v2` reranks the top 15 and keeps the top 5–8.
- Every mode can be switched by a config flag, so the eval can compare them.

### Answering
- **Basic RAG** (`answer/`): one filtered lookup per report the question names, up to 12
  numbered passages, and one LLM call returning JSON. The LLM does any arithmetic.
- **Agent** (`agent/`): a hand-written plan-and-execute pipeline (rather than a framework),
  making 2–4 LLM calls per question. The LLM plans and writes the text; code fetches
  passages, checks every extracted value against its passage, and applies two rules:
  - prefer consolidated figures, mentioning standalone ones when both appear;
  - prefer the later report's restated comparative over the original figure.

  All arithmetic goes through `calculate()`, which parses with `ast`, allows a whitelist of
  operators and functions, and converts crore, lakh, million and billion first.
- **Citations:** the model cites `[S3]`, and code maps that to "TCS FY25, p. 179". The link
  opens the PDF at `pdf_page`. When retrieval finds nothing relevant, the answer is "Not
  found in the reports".

### App (`api/`, `frontend/`)
- FastAPI streams each agent step as it happens.
- The React UI shows:
  - the answer with page citations, each opening that page in a side panel;
  - a card with the plan, each value with its page, and each calculation written out, e.g.
    `(12.56 − 10.44) / 10.44 × 100 = 20.31%`;
  - the raw step timeline.
- Light and dark themes have every text colour checked for WCAG AA contrast by a test.

## Phase 2: retrieval results

61 questions, of which 57 have source pages, giving 84 sources; one source is 1.2 points.
- One filtered retrieval per (question, report).
- A source is a hit at k if any chunk from its page is in the top k.
- Cross-company questions use one query per company, as the agent issues them.
- Latency is per call, with models loaded.

| Config | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 | Median latency |
|---|---|---|---|---|---|
| BM25 | 36% | 44% | 46% | 0.23 | 59 ms |
| Vector (bge-small) | 32% | 48% | 49% | 0.26 | 91 ms |
| Hybrid (RRF) | 45% | 57% | 60% | 0.35 | 154 ms |
| Hybrid + MiniLM reranker | **48%** | **61%** | **61%** | **0.36** | 1.6 s |

- **Filters:** unfiltered hit@10 drops to 31 / 38 / 40 / 40%, so company/year filters are
  worth 10–21 points.
- **Weakest type:** cross-company, at 30% hit@5 even with the reranker. The miss is mostly
  the consolidated P&L pages.
- **Full tables:** in `eval/retrieval_results.md`.
- **Current index:** after the ingestion fixes and the switch to exact vector search, hybrid
  scores 51% / 63% and hybrid + reranker 46% / 61% (hit@5 / hit@10). The LLM evals run on
  this index.

## Phase 3: answer results (basic RAG)

| Metric | Result |
|---|---|
| **Overall accuracy** | **43/61 (70%)** |
| Numeric answers within 1% | 32/43 |
| Text answers (LLM-graded) | 7/14 |
| Not-found questions refused | 4/4 |
| False refusals (answerable but refused) | 13/57 |
| Reference page in the prompt | 58% of sources |
| Reference page cited in the answer | 31% of sources |
| Median latency (retrieval + LLM) | 3.4 s |

What this shows:
- **Lookups are mostly solved: 81%.**
- **Multi-report questions are not:** cross-year and cross-company are each 38%. One
  retrieval per report often misses one of the needed pages, and the model then tends to
  refuse rather than guess. That gives 13 false refusals across all types, while all 4
  unanswerable questions are correctly refused.
- **"Cited" is a strict lower bound:** reports print key figures on several pages
  (highlights, management discussion, statements), and only the reference page counts.

These gaps are what the agent targets: one sub-query per company and year, a retry when a
value is missing, and arithmetic in code.

**Agent results:** ⏳ *evaluation in progress*. They will appear in the results table at
the top.

## Key engineering findings

The full log, with alternatives and measurements, is in [DECISIONS.md](DECISIONS.md).

### 1. A broken font map silently corrupted TCS's numbers
- In the first TCS FY25 PDF, Calibri's character map was broken: glyph numbers came out
  instead of characters.
  - The digit 0 became `Ϭ` (U+03EC) and 4 became `ϰ`, so revenue read `2,55,32ϰ`.
  - Some digits and letters were dropped entirely.
  - 23.1% of numeric table cells were affected, and nothing failed loudly.
- **Fix:** the copy TCS filed with the stock exchanges, which has 0 suspicious characters
  across all 337 pages. That fixes digits, letters and page numbers at once, where a
  glyph-mapping hack could not have recovered the dropped characters.
- **Guard:** ingestion now measures the share of suspicious characters (CID codes,
  Greek/Coptic, Cyrillic, private-use) per report and flags anything over 0.1%.
  - The broken copy scored 0.68%; the cleanest-scoring clean report scored 0.005%.
  - A 1% threshold, the first idea, would have missed it, because dropped characters can't
    be counted.

### 2. Docling dropped all text inside pictures
- An eval question asked who signed TCS's CEO letter. The name was in the PDF's text layer,
  but in no chunk.
- **Cause:** Docling attached the sign-off as a caption to the signature image, and
  docling-core's item iterator skips picture children by default.
- **Fix:** one flag (`traverse_pictures=True`). It recovered 300 chunk texts on 207 pages,
  61,817 characters across the six reports: names with roles, letter sign-offs, committee
  memberships and infographic figures. Tables were unchanged.
- The signature chunk is now retrieved first.
- **Open caveat:** chart text arrives without its structure.

### 3. Approximate search made results depend on the build
- Rebuilding the index with identical text changed hit@10 by 1–3 sources.
- **Cause:** Chroma's HNSW index is approximate. Its top 50 shared 49.0 of 50 documents with
  exact search on average, and only 44 for one question, and which ones it missed depended
  on insertion order.
- That also changed LLM prompts, which invalidated cached answers and made runs on
  different builds incomparable.
- **Fix:** exact cosine search in numpy over the stored embeddings, with ties broken by id;
  Chroma stores only.
  - At about 2,000 vectors per report it is faster than HNSW: 37 ms against about 90 ms.
  - It found 1–3 more sources.
- **Verified:** two builds from scratch give identical eval output, line for line, across
  all 84 per-source rank rows.
- At hundreds of reports an approximate index would return, with a fixed seed and a rerun
  eval after each rebuild.

### 4. Reranker: choosing on latency, because accuracy didn't separate the options
- The first choice, `bge-reranker-base` over the top 30 at 512 tokens, took 35.7 s per call
  on this CPU.

  | Reranker | Source hit@10 | Median latency |
  |---|---|---|
  | none (hybrid) | 47% | 145 ms |
  | bge-reranker-base, top 30, 512 tokens | 50% | 35.7 s |
  | bge-reranker-base, top 15, 256 tokens | 45% | 7.4 s |
  | **MiniLM-L-6, top 15, 256 tokens** | **50%** | **1.4 s** |

  (Earlier 38-source set, so one source is 2.6 points.)
- Every option was within 2 sources of the others, so bge's quality edge isn't measurable
  at this sample size.
- MiniLM over the top 15 is the only option under the 2 s budget.
- 256 tokens is enough because each document leads with its context header, units and
  column names.
- **Honest caveat:** on raw questions the reranker adds nothing over hybrid. Its gain comes
  from the per-company sub-queries.

## Setup (Windows, PowerShell)

Needs Python 3.11+ and Node 20.19+. Everything runs on CPU, and the LLMs are free tiers.

```powershell
git clone https://github.com/heyfn/annuallens.git
cd annuallens
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# API keys (free tiers): Groq is the main provider, Gemini the interactive fallback
Copy-Item .env.example .env
notepad .env        # set GROQ_API_KEY and GEMINI_API_KEY
```

Download the six annual reports into `data/raw/`, named `infosys_FY24.pdf`,
`infosys_FY25.pdf`, `tcs_FY24.pdf`, `tcs_FY25.pdf`, `wipro_FY24.pdf` and `wipro_FY25.pdf`.
For TCS FY25, use the copy filed with NSE/BSE; see finding 1.

### Build the data

```powershell
python -m ingest.run_ingest          # parse + chunk every PDF (Docling: 1.5-2 h per report on CPU, cached)
python -m retrieval.build_index      # BM25 + embeddings (about 30 min on CPU; later runs embed only changes)
```

### Ask from the command line

```powershell
python -m agent.ask "By what percentage did Wipro's consolidated basic EPS change from FY24 to FY25?"
python -m answer.ask "What was TCS's consolidated revenue from operations in FY25?"   # basic RAG
```

### Run the web app

```powershell
# terminal 1: the API (loads the models in the background, about 25 s)
$env:ANNUALLENS_LLM = "live"        # or "offline" (cached answers only) or "fake" (canned demo, no models)
uvicorn api.app:app --port 8000

# terminal 2: the frontend
cd frontend
npm install
npm run dev                         # open http://localhost:5173
```

- `live` uses Groq and falls back to Gemini when Groq is rate-limited.
- `offline` serves only answers already in the LLM cache and never makes a request.
- `fake` runs the real agent code on canned passages and replies, for UI work without
  models or keys.

### Tests and evals

```powershell
pytest                               # Python tests (no models or API calls needed)
cd frontend; npm test; cd ..         # frontend tests
```

On Windows, run `npm test` from a path with an upper-case drive letter (`D:\...`). Vitest
finds no tests when started from `d:\...`.

```powershell
python -m eval.retrieval_eval --out eval/retrieval_current.md   # retrieval, no LLM (the default output is the Phase 2 record)
python -m eval.answer_eval --system answer             # basic RAG answers (uses LLM quota)
python -m eval.answer_eval --system agent              # agent answers
python -m eval.answer_eval --system agent --questions eval/heldout.json   # held-out, once
```

Reported eval runs use one provider throughout. If the daily free quota runs out, the run
stops without writing results; rerun the same command later and it continues from the
response cache.

## Repository layout

```
ingest/      PDF parsing (Docling), chunking, metadata, text-quality check
retrieval/   BM25, vector search, hybrid fusion, reranker, config
llm/         one LLM client: Groq + Gemini, retries, rate-limit pacing, disk cache
answer/      basic RAG answers with citations
agent/       plan-and-execute agent, calculator, tools, basis/restated rules
api/         FastAPI app
frontend/    React + Tailwind app
eval/        question sets, eval runners, results
tests/       pytest suite
DECISIONS.md design decisions: what was chosen, the alternatives, and why
```

## Limitations

- **Small corpus:** six reports from three companies in one sector, so the cross-company
  questions are like-for-like by design.
- **Small eval set:** 61 questions. Differences of a question or two are noise, and every
  table above reports counts, not just percentages.
- **Chart text has no structure:** text from infographics is kept but unlabelled, so a
  number from a chart can be picked up without what it measures.
- **No upload:** parsing a new report takes 1.5–2 hours on CPU, so the app selects among
  the indexed reports.

Demo video: ⏳ *coming soon*.
