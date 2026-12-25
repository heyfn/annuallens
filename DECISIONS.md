# Design decisions

Each entry: what was chosen, the alternatives, and why.

## Phase 1: Ingestion

### 1. Docling as the main parser, pdfplumber only as a per-file fallback
- **Chosen:** Docling (layout model + TableFormer) for all reports. If Docling raises on a
  file, that file is re-parsed with pdfplumber (page text + `extract_tables`), and the
  output JSON records `"parser": "pdfplumber"`.
- **Alternatives:** pdfplumber/PyMuPDF only; Unstructured; LlamaParse (paid API).
- **Why:** Annual reports have multi-row headers, merged cells and two-column layouts.
  Docling recovers table structure and reading order, and labels headings, which
  heading-based chunking needs. pdfplumber has no notion of headings, so it is a last resort,
  not a peer. Local and free, which keeps eval runs cheap and repeatable.

### 2. OCR off
- **Chosen:** `do_ocr=False`.
- **Alternatives:** OCR on every page.
- **Why:** Listed Indian companies publish born-digital PDFs with a text layer. OCR adds
  minutes per report on CPU and can introduce digit errors, which are fatal for financial
  numbers. Revisit if a scanned report turns up (the chunk count would be near zero).

### 3. A flat "elements" list between the parser and the chunker
- **Chosen:** `parse_pdf.py` turns a Docling document into a list of plain dicts
  (`heading` / `text` / `table`, each with `page`). The chunker only sees these.
- **Alternatives:** chunk directly from the Docling document; use Docling's HybridChunker.
- **Why:** The chunker and table logic can be unit-tested in milliseconds without models or
  PDFs, and the pdfplumber fallback just has to produce the same dicts. HybridChunker was
  skipped because I want explicit control over two rules below (one page per chunk, tables
  as separate records).

### 4. Chunk by section heading, never across a page, max 1,500 characters
- **Chosen:** A new chunk starts at every heading and every page break. Paragraphs under the
  same heading on the same page are packed together up to `MAX_CHUNK_CHARS = 1500`; longer
  text is split at sentence ends. The limit is written into every output file
  (`chunk_max_chars`).
- **Alternatives:** fixed-size windows with overlap; semantic chunking; chunks that span pages
  with a page range.
- **Why:**
  - Headings keep one topic per chunk ("Risk Management" does not bleed into "Dividend").
  - One page per chunk means every citation is a single exact page, which the eval's
    retrieval hit rate ("was the correct page retrieved?") depends on.
  - 1,500 chars (~350 to 400 tokens) stays under bge-small's 512-token limit with room for a
    heading prefix later, so nothing is silently truncated at embedding time.
  - No overlap: section and page boundaries already give natural breaks, and overlap
    would double-count text in BM25.
  - Chunk size is a variable to test in Phase 5, not a settled choice.

### 5. Two section fields: raw heading and a broad category (category dropped, see 23)
- **Chosen:** `section` = the nearest heading text as printed; `section_category` = one of
  ~12 fixed buckets (Risk factors, Balance sheet, Directors' report, ...) from keyword rules,
  else "Other".
- **Alternatives:** raw heading only; LLM classification of each section.
- **Why:** Raw headings differ between companies ("Board's Report" vs "Directors' Report"),
  so filtering needs a shared vocabulary. Keyword rules are free, deterministic and easy to
  extend; an LLM classifier can be added later if the eval shows misfiled sections matter.

### 6. Reject suspicious headings
- **Chosen:** A Docling heading is kept only if it is at most 120 chars and more than half
  letters; otherwise it is treated as body text.
- **Why:** Docling labels bold figures ("12,345") and bold full sentences as section headers
  in financial statements, which would start bogus sections and cut chunks short.

### 7. Tables stored twice: structured record + summary chunk
- **Chosen:** Each table becomes (a) a record in `tables` with `columns` and `rows` for
  `get_table(id)` and calculations, and (b) a chunk of `type: "table"` whose text is a
  summary, linked by `table_id`. Multi-row headers are joined per column
  ("Consolidated / FY24").
- **Alternatives:** embed the markdown table directly; LLM-written table summaries.
- **Why:** Embeddings of raw grids of numbers retrieve badly, but the agent needs exact cells
  to compute margins. The summary is deterministic (context line, column names, rows as
  text, and row labels beyond the first 15). No LLM call: ingestion stays free and
  reproducible, and row labels like "Revenue from operations" carry most of the search
  signal. An LLM summary is a candidate experiment for Phase 5.

### 8. Page footers dropped; page headers kept as `document_part` (see 13)
- **Why:** Repeated lines like "Annual Report 2023-24 | 45" add noise to every chunk and
  distort BM25, so footers are dropped (page numbers are read separately, see 11).
  Running headers like "Consolidated Financial Statements" say which part of the report a
  page belongs to, so they are kept as metadata instead of text.

### 9. Company and fiscal year come from the file name
- **Chosen:** Files must be named like `tcs_FY24.pdf` or `hdfc-bank_FY25.pdf`.
  FY follows the Indian convention: FY24 = April 2023 to March 2024.
- **Alternatives:** detect from the cover page text.
- **Why:** Cover pages say "2023-24", "Integrated Annual Report 2024" or nothing usable;
  detection would be fragile for four companies. The parser rejects unknown names loudly
  instead of guessing.

### 10. One JSON file per report
- **Chosen:** `data/processed/<Company>_<FY>.json` with report metadata, `chunks`, `tables`,
  parse time and parser used. Already processed reports are skipped unless `--force`.
- **Why:** Parsing a 300-page report takes minutes on CPU; caching per report means
  Phase 2 experiments never re-parse. JSON is easy to inspect by hand when a citation looks
  wrong.

### 11. Two page numbers on every chunk: `pdf_page` and `printed_page`
- **Chosen:** Every chunk and table stores `pdf_page` (1-based position in the PDF file) and
  `printed_page` (the label printed on the page: `"288"`, a spread range like `"42-43"`, or
  `null`). Citations show `printed_page`; the UI opens the PDF with `#page=<pdf_page>`.
  The eval set records both for every source (format below).
- **Alternatives:** PDF page only; printed page only; compute printed page as
  `pdf_page + offset`.
- **Why:**
  - The two differ, and not by a fixed amount across reports. The Infosys FY24 file in
    `data/raw` is an excerpt whose first page is printed page 287; a full report starts
    numbering after the cover pages.
  - A reader checks a citation against the printed number. A PDF viewer can only jump
    to a position. Storing both serves both, with no lookups at answer time.
  - A single offset would be wrong after unnumbered inserts and spreads, and would hide
    pages where detection failed.
- **Detection rule** (`ingest/pages.py`, pdfplumber word boxes, independent of Docling):
  - Look only at the outermost line of the bottom 10% of the page, then of the top 10%.
    Table rows and signature blocks just above a footer often end in numbers too. A real
    case is PDF page 41 of the Infosys file, where currency rows ending in "49" sit inside
    the footer band.
  - Accept an integer 1 to 1500 at the left or right end of that line. Years and values
    like "2023-24" or "24,095" are rejected.
  - A line with consecutive numbers at both ends is a two-page spread: `"n-(n+1)"`.
    Non-consecutive numbers at both ends give `null`.
  - If the outermost line looks like a table row (more than 3 words, mostly numbers or
    dashes), the page gets `null`; the next line up is not tried. Real case: PDF page 15,
    a landscape table whose printed number is rotated into the side margin.
  - If the header and footer disagree, the page gets `null`. Nothing is inferred from
    neighbouring pages.
- **Why null instead of guessing:** a wrong page number in a citation is worse than an
  honest "PDF p. 15". Each output file stores the full `printed_pages` map and
  `printed_pages_found`, so gaps are visible. On the Infosys FY24 excerpt, 77 of 79 pages
  are detected, all consistent with printed = PDF + 286; pages 1 (index, no footer) and
  15 (rotated number) are `null`.
- **Citation format:** `Infosys FY24, p. 288`, `pp. 42-43` for a spread, or
  `PDF p. 15` when there is no printed number.
- **Eval source format (Phase 5):** each source in `eval/questions.json` is
  `{"company", "fiscal_year", "pdf_page", "printed_page"}`. Retrieval hit rate is scored on
  `pdf_page`, which is always present and unique. A spread is one PDF page, so a range
  like "42-43" causes no ambiguity.

### 12. Year rows join the table header; unlabeled amount rows are flagged, not labelled
- **Problem found:** Docling marks only the first header row. In the Infosys P&L
  (printed p. 300) the columns came out as "Year ended March 31," twice, with
  `['', '', '2024', '2023']` as a data row, so nothing said which column was FY24.
- **Chosen:** Rows directly below the header whose first cell is empty and whose other
  cells all name a period join the header. Period names include "2024", "2023-24", "FY24",
  "FY 2024", "Fiscal 2024" and "As at March 31, 2024". Columns become
  "Year ended March 31, / 2024".
  Rows are now `{"cells": [...], "is_total_candidate": bool}`. The flag is true when the
  first cell is empty and the rest are amounts or nil dashes (e.g. `['', '', '26,248',
  '24,108']`).
  Two more header patterns found on the real file:
  - **Units line as header:** in 23 tables Docling marked only "(In ₹ crore)" as the
    header, so the real header rows became data. Unit rows at the top are now lifted out
    into a `units` field (also written into the table summary), and the header starts
    after them.
  - **Multi-row headers:** Docling repeats the first header cell ("Particulars") on every
    extra header row. Rows that repeat it and hold no amounts join the header.
  Result on Infosys FY24: tables with duplicate column names fell from 40 to 20. The rest
  are mostly two-level group headers where the second level is missing (e.g. "As at
  March 31, 2024" over two unnamed sub-columns), plus 2 signature blocks parsed as tables.
- **Alternatives:** trust Docling's header flags; label unlabeled rows "Total"; drop them.
- **Why:** A calculation tool needs to know which column is which year. Unlabeled rows are
  usually subtotals, but of what (one group, or everything above) can't be told from
  the grid. A made-up "Total" label would be a guess presented as fact, so the row is
  only flagged and the agent decides with the table in view.

### 13. `document_part` from running headers, never used as `section` (detection rule replaced, see 21)
- **Problem found:** "Consolidated Financial Statements" is printed at the top of every
  page, and Docling labels it a section heading. It became the section of 108 of 400
  chunks, overwriting real headings (e.g. RSU grants, printed p. 334).
- **Chosen:** A running header is (a) any Docling page header, or (b) a heading that opens
  at least 3 pages, or 10% of the pages if that is more. Text containing "annual report"
  (the report title) is excluded. It is stored on every chunk and table as `document_part`,
  carried forward over pages without one. It never sets the section. When the part
  changes, the section resets, so a section from one part can't leak into the next.
- **Alternatives:** delete such headings; a fixed list of known part names.
- **Why:** Deleting loses useful context. In a full report "Consolidated" vs "Standalone"
  statements decides which number is meant. A fixed list would break across companies.
  The "opens many pages" test is what separates a running header from a heading that just
  repeats inside the text, like "Accounting policy" (37 chunks, under many different notes).

### 14. "(contd.)" stripped from headings; continued tables linked
- **Chosen:** "(contd.)", "- Continued" and "(Cont'd)" are removed from headings, so a
  continued section keeps one name. A table gets `continues_table_id` pointing at the
  previous table only when all of these hold:
  1. That table is on the previous page.
  2. Nothing but headers, the same heading, or short lines like "(₹ in crore)" come
     between them.
  3. Both have the same number of columns.
  4. There is evidence: the section was re-announced with "(contd.)" on the new page, or
     the headers match.
- **Header match** (`headers_match`) ignores unit phrases and compares words per column:
  one header's words must all appear in the other. This is because Docling writes the
  same printed header differently on each page: "(In ₹ crore) Total" vs "Total", and
  "As at March 2024" vs "As at March 31, / 2024".
- **Measured on Infosys FY24:**
  - Column count alone gave 19 links.
  - Exact header equality gave 8, losing real continuations (business segments, other
    financial assets, subsidiary lists).
  - Word-based matching gives 16.
  - The pages 29 → 30 link was first suspected wrong (rows switch to "Estimated useful
    life"). The PDF shows it is the same intangible-assets table, with the same headers
    repeated, so it is correct.
- **Alternatives:** merge the parts into one table; link on column count alone.
- **Why:** Linking keeps each part's own page for citations, while `get_table` can follow
  the link to rebuild the full table. A missing link is safer than linking two unrelated
  tables. Tables whose headers Docling broke (placeholders like `col_3`) are never linked
  by header; they still link through "(contd.)".

### 14a. Signature blocks dropped
- **Chosen:** A table with a signatory marker ("DIN", "Membership No", "on behalf of the
  Board", "Firm's Registration No") and no amount cells is not stored.
- **Why:** Docling lays out the signature block after each statement as a table. It holds
  no data, but its names and DINs would match queries about directors. Requiring "no amounts"
  keeps any real table that merely mentions the Board. 5 such tables removed from
  Infosys FY24.

### 15. Text chunks under 100 characters merged into the next chunk on the same page
- **Chosen:** `MIN_CHUNK_CHARS = 100`. A short text chunk is prepended to the next chunk on
  its page, whether that is text or a table summary. Several short chunks in a row all
  move on together. A short chunk that is last on its page stays as is.
- **Why:** The first run had chunks as short as 12 chars: unit lines, one-line notes,
  fragments. On their own they are too short to retrieve but crowd results. Before a table
  they are often the units ("(₹ in crore)"), which belong next to the table.
- **Trade-off:** the merged text takes the next chunk's section. That is usually right, since
  a line just above a table describes it, but a stray line could be filed under the following
  section.

### 16. Docling output cached as JSON, in resumable 25-page batches
- **Chosen:** `data/cache/docling/<Company>_<FY>/pages_0001-0025.docling.json` and so on,
  each with a `.meta.json` holding that batch's Docling time.
  - `--force` rebuilds chunks from the cache in seconds; `--reparse` deletes the cache and
    runs Docling again.
  - After each batch, progress is printed and appended to `data/processed/ingest.log`:
    pages done, batch time, and minutes left (average time per page so far × pages left).
- **Crash safety:**
  - Each file is written to `.tmp` and then renamed, so a final name only ever holds a
    complete file.
  - The `.meta.json` is written last, and a batch without one counts as unfinished.
  - A rerun resumes at the first page no finished batch covers, and a new batch never
    overlaps an existing one.
  - A crash therefore loses at most the batch in progress, about 25 pages or ~7 minutes
    at measured speeds.
- **Alternatives:** one cache file per report (the first version); per-page files; no cache.
- **Why:**
  - Docling took 25 min for the 79-page excerpt, and a full report takes 1.5–2 hours.
  - The laptop already shut down once mid-task and corrupted half-written files in the
    venv, so losing a 2-hour parse is a real risk.
  - 25 pages keeps the loss small while adding few files and only one model load per run.
  - Docling keeps absolute page numbers when given a page range, so batches join
    without renumbering.
- **Trade-off:** Docling sees each batch alone, so reading order or a table split exactly
  at a batch boundary is handled per batch. Continued tables are still linked across the
  boundary, because linking happens after the batches are joined.

### 17. Scope: 6 reports (Infosys, TCS, Wipro x FY24, FY25)
- **Chosen:** 3 companies x 2 years instead of 4 x 4.
- **Why:** At ~19 s/page on this laptop (i3-1005G1, 2 cores), 16 full reports would take
  over 24 hours to parse. Three IT services peers report the same metrics (margin,
  attrition, headcount), so cross-company questions compare like with like. Two years still
  allow cross-year questions. HDFC Bank was dropped because bank financials use different
  line items, which would make most cross-company comparisons meaningless.

### 18. Docling settings: keep ACCURATE table mode, 4 threads (measured)
- **Test:** PDF pages 21–30 of Infosys FY24 (1.7 tables/page, same as the whole file),
  each config in its own process, model loading excluded, run one after another on the
  i3-1005G1 (2 cores / 4 threads, 7.8 GB). Quality is measured against ACCURATE/4 threads:
  share of its table cells found on the same page, and tables with an identical grid.

  | Config | s/page | Cell recall | Identical tables |
  |---|---|---|---|
  | accurate, 4 threads (current) | 16.7 | 100% | 17/17 |
  | fast, 4 threads | 8.8 | 91.5% | 7/17 |
  | accurate, 2 threads | 16.8 | 100% | 17/17 |
  | fast, 2 threads | 8.7 | 91.5% | 7/17 |
  | no table model (diagnostic) | 2.9 | – | – |

- **Findings:**
  - The table model is ~83% of the parse time.
  - Thread count makes no difference on this CPU.
  - FAST halves the time, but loses 3.9% of numeric cells (18 of 457) and merges rows:
    "Amortization expense" and "Deletions" become one cell, and two row labels on the PP&E
    roll-forward run together.
- **Chosen:** ACCURATE, 4 threads.
- **Why:** A merged row moves values next to the wrong label. That gives a wrong answer
  that looks right, which is worse than a slow parse. Parsing is a one-off cost
  per report and is cached (16). The query-time path is unaffected.
- **Time budget:** text-only pages cost ~3 s and table-heavy pages ~17 s. Six full reports
  of ~300–350 pages should take roughly 5–9 hours in total, run overnight.

### 19. TCS FY25: the stock-exchange copy replaces a PDF with a broken font map
- **Problem found:** in the first TCS FY25 PDF, Calibri's character map is broken. Glyph
  numbers come out instead of characters: pdfplumber shows `(cid:1004)`, and Docling turns
  each one into the code point with that number, so the digit 0 became U+03EC `Ϭ` (glyph
  1004), 4 became `ϰ` (1008), and so on. Revenue read `2,55,32ϰ`. Docling also dropped some
  digits that pdfplumber reads (`24.` for 24.3) and some letters ("Stan alo e").
  - 23.1% of numeric table cells held look-alike characters, and 3.3% had split or lost
    digits.
  - 35 pages had no printed page number. On 28 of them the header number itself was
    broken (`1(cid:1004)2` = 102); the other 7 are covers.
- **Chosen:** the copy TCS filed with NSE/BSE (`data/pending/tcs_FY25_exchange.pdf`).
  - Checked with pdfplumber before any Docling run: 0 suspicious characters in all 337
    pages, against 2.55% in the first 20 pages of the old copy.
  - Its page 1 is the covering letter to the exchanges, so PDF and printed page numbers
    differ by one more than before. That is harmless, because pages are detected one by
    one (11).
  - The old PDF and its Docling cache are kept in `data/samples/` for comparison.
- **Alternatives:**
  - Map the glyphs back (U+03EC–U+03F5 → 0–9, `й` → %, `͘` → .). This is exact for digits
    and runs on the cache in seconds, but cannot recover dropped digits or letters.
  - Re-read every cell's text from pdfplumber at Docling's cell boxes.
  - OCR the whole report, which is slow and adds OCR errors.
- **Why:** a clean source fixes every symptom at once (digits, letters, page numbers) with
  no special-case code that applies to one file. The mapping would have stayed as
  permanent code for one bad PDF.

### 20. Text-layer corruption check in ingestion
- **Chosen:** `ingest/quality.py` counts suspicious characters over all chunk text, table
  headers and cells.
  - Suspicious means: `(cid:N)`, spacing modifiers and combining marks, Greek/Coptic,
    Cyrillic, the private-use area, and U+FFFD.
  - The share is written to every output JSON (`text_quality`) and to the "done" line in
    `ingest.log`. Above `FLAG_SHARE` (0.1%) the report is flagged and a WARNING line is
    logged.
- **Not counted:** control characters. Wipro and TCS use `\x07` as a bullet (up to 0.09%
  of characters), which is harmless.
- **Measured** with this exact measure, before the fixes in 19:

  | Report | Suspicious share |
  |---|---|
  | Infosys FY24 / FY25 | 0.000% / 0.000% |
  | TCS FY24 | 0.002% (bullets from a symbol font) |
  | Wipro FY24 / FY25 | 0.005% / 0.000% |
  | **TCS FY25, old copy** | **0.68%** |

- **Threshold: 0.1%, not the 1% first proposed.** At 1% the old TCS FY25 copy would *not*
  have been flagged. Each broken glyph is one character, and dropped characters can't be
  counted at all, so even badly broken text scores well under 1%. 0.1% is 7x below the
  broken copy (0.68%) and 20x above the highest clean report (Wipro FY24, 0.005%).
  - **Tests:** the old copy is flagged and a clean report is not, run on the real files in
    `data/` when present. A synthetic case with the same measured counts pins the
    threshold, so it holds on a fresh clone.
  - **Risk:** a fourth company with more symbol-font bullets could be flagged without a
    real problem. A flag is a warning to inspect the report, not a failure, so a false
    alarm costs a look and no data.
- **Alternatives:** detect at the PDF level with pdfplumber (catches `(cid:N)` but needs a
  second pass over the file); compare digits between Docling and pdfplumber (more exact,
  more code).
- **Why:** it is cheap and runs on what the pipeline actually produced. A broken font map
  is otherwise invisible until a wrong number reaches an answer.

### 21. Running headers by frequency and position; real parts for Wipro
- **Problem found:**
  - The old rule ("a heading that is the *first* element on many pages") missed headers
    preceded by something else on the page. "Notes to the Consolidated Financial
    Statements" was the section of 713 Wipro chunks; TCS's notes header, spelt three ways,
    was the section of about 230.
  - Wipro's page headers are a navigation bar: all seven tabs on every page, with the
    current one shown only by colour. So every Wipro chunk was "Reporting Context" or
    "Value Creation for Stakeholders".
  - Unit lines became parts ("(In ₹ crore)" on 573 Infosys FY25 chunks), and so did dates
    ("As of March 31, 2024") and page numbers glued to headers ("70 Management Discussion
    and Analysis").
- **Chosen** (`find_document_parts`; header text compared ignoring case and spacing):
  - **(a) Page headers,** except navigation bars. A header counts as navigation when it is
    one of 3 or more repeated headers on the same page.
  - **(b) Headings in the top 12% of the page,** on at least 3 pages, and in that band on
    at least 80% of the pages where they appear at all. Measured on the cache:
    - Part names are at the top on 93–100% of their pages ("Notes to the Consolidated
      Financial Statements": 170 of 170).
    - Repeated sub-headings never are ("Accounting policy": 0 of 25; signatory names:
      0).
    - "Leadership Indicators" (6 of 9, 67%) is the borderline case the 80% excludes.
  - **(c) A title heading at the top of a page** that starts "Standalone/Consolidated
    Financial Statements" starts that part. Infosys FY25 announces its statements once,
    with no running header; without this, its BRSR part ran on over pages 181–356.
    - The titles of the primary statements count too: "Consolidated Statement(s) of …"
      and "Consolidated/Standalone Balance Sheet".
    - Wipro's IFRS statements follow the US auditor's report with no running header, so
      they had inherited "Report of Independent Registered Public Accounting Firm" as
      their part (FY25 pp. 377–383, e.g. the statement of financial position).
    - Checked against the previous outputs: only Wipro changed, 11 pages per year (the
      IFRS statements and the cash-flow pages, now all "Consolidated Financial
      Statements"). Infosys and TCS are unchanged, because their page headers win.
    - IFRS vs Ind AS statements share this part name; the section ("Consolidated
      Statement of Income") still tells them apart.
  - **Never parts:** unit lines, dates, the report title, page numbers, and text over 70
    characters. A page number at either end of a header is stripped (a trailing year is
    kept).
  - The part's name is its most common spelling. A page header wins over a heading on the
    same page.
- **Alternatives:**
  - Read the active Wipro tab from its colour: the tabs are not in pdfplumber's text layer
    at all, so this needs more digging.
  - Use the table of contents for page ranges.
  - Keep a fixed list of part names per company.
- **Why:** position plus frequency is what makes a running header, for every layout seen
  here, with no company-specific code. The one-off title rule (c) is the only
  name-based rule, and it covers the part that matters most for numbers: standalone vs
  consolidated.
- **Known gaps:** see 26.

### 22. Unit lines and signatories are never sections
- **Chosen:** these headings are skipped; the current section continues:
  - parenthesised unit lines: "(` crore)" (TCS's rupee glyph), "(In ₹ crore)",
    "(C in millions, …)";
  - signatory names followed by a role line ("Anand Subramanian" → "Partner Membership
    No.", "Aparna C. Iyer" → "Chief Financial Officer");
  - firm lines ("For Deloitte Haskins & Sells LLP");
  - headings that are only a role ("Company Secretary").

  The role must end at a word boundary, and the role line must be short (≤120 chars). That
  way "Directors are appointed…" or "Chairman's letter…" after a heading don't count.
- **Why:** "(` crore)" was the section of 51 TCS chunks, and signatory names of about 50.
  The section name goes into each table summary, so a wrong one misleads retrieval.

### 23. `section_category` dropped
- **Chosen:** removed from chunks and code.
- **Why:** 66–93% of chunks were "Other", so it filtered nothing. Phase 2 filters by
  company and year only. A risk-factors question is better served by retrieval on the
  heading text than by a keyword bucket. A real classifier (LLM or rules per company) can
  come back if the eval shows a need.

### 24. Stray spaces inside numbers removed in table cells
- **Chosen:** spaces next to a thousands or decimal separator between digits are removed:
  "2, 59, 286" → "2,59,286", "26 . 5" → "26.5". This applies only when the result is a
  single amount, so "Notes 3, 4" is untouched.
- **Not changed:** "58 2" (no separator), which could be two numbers.
- **Why:** the calculator and the 1% numeric grading need a parseable number. A space
  inside one would otherwise turn it into text or two values.

### 25. Printed-page map cached per report, keyed on the PDF's hash
- **Chosen:** `cached_printed_pages` saves `detect_printed_pages`' result to
  `data/cache/docling/<Company>_<FY>/printed_pages.json`. It is reused while both of these
  are unchanged:
  - the PDF's SHA-256;
  - `DETECTOR_VERSION` in `ingest/pages.py`, which is bumped when the detection rule
    changes.
- **Why:** with the Docling output cached, the pdfplumber pass was most of a rebuild:
  1–3.5 minutes per report, about 15 minutes for all six.
  - Hashing a 25 MB PDF takes under a second.
  - The key is the content, not the file name or timestamp. TCS FY25 was replaced by a
    different PDF under the same name (19), and a name-based cache would have kept the
    old page numbers without any error.
- **Alternatives:** key on file size and modification time (cheaper, but copying a file
  can keep the time); no version number (a rule change would silently keep old maps).
- **Not covered:** the Docling batches themselves are not tied to a PDF hash. When TCS
  FY25 was replaced, its old batches were moved aside by hand. Replacing a PDF still
  needs `--reparse`.

### 26. Known issues (documented, not fixed)
- **Wipro's narrative front section has no `document_part`:** FY24 pp. 1–73 and FY25
  pp. 1–99.
  - Its page headers are a navigation bar with all seven tabs on every page; the current
    one is shown only by colour. The tabs are not in pdfplumber's text layer either (21).
  - Effect: questions about Wipro's strategy or narrative get no part-level context. The
    section heading still applies.
  - A possible fix is the report's table of contents, which maps page ranges to parts.
- **Wipro FY24 pp. 74–89 are labelled "Reporting Context Reporting Context",** from a
  doubled page header. Harmless, but untidy.
- **Wipro FY24 pp. 342–343 (the US auditor's report) carry "Notes to the Consolidated
  Financial Statements".** That heading is at the top of only 2 pages, under the 3-page
  minimum.
- **Section names that run on too long.** A heading followed by many pages of tables with
  no headings of their own keeps its name over all of them. For example, "Close members
  of Key management personnel:" is the section of 100 Wipro chunks, covering subsidiary
  and related-party tables, and "Impairment" covers PP&E tables at Infosys.
  - Effect: the section in a table summary can mislead retrieval.
  - A possible fix: let a table's caption or first row name its section when no heading
    precedes it on the page. To be judged on retrieval hit rate in Phase 2/5.

## Phase 2: Retrieval

### 27. Index text built at index time, with a context header first
- **Chosen:** `retrieval/documents.py` turns each processed chunk into the text that BM25
  and the embedder see. The stored chunk text is unchanged. Every document starts with
  `"<Company> <FY> annual report | <document_part> | Section: <section>"`.
- **Table documents** are rebuilt from the structured record, not the Phase 1 summary:
  - `Units:` — the table's units, normalised to "INR crore", "INR million", "USD million",
    and so on;
  - `Years:` — fiscal years named in the column headers;
  - `Columns:`, then up to 40 rows in full, then the labels of the rest.
  The page number is left out: it is metadata, and in the text it is noise for BM25.
- **Units when the table states none:** `Units: not stated on the table (report mostly
  uses INR million)`, using the unit most common among the report's tables.
  - Measured: only 31–47% of Infosys and TCS tables state units, and 4–5% of Wipro's.
    Wipro states its unit once per statement, on a text line.
  - The rupee sign comes out as a different glyph per font (₹, ` at TCS, C/H/I/K at
    Wipro). These are recognised only before a unit word ("H in million"), and only as
    capitals.
  - The wording keeps the source of the unit honest: stated on the table, or the report's
    usual one.
- **Years:** questions say "FY25"; tables say "Year ended March 31, 2025", "2024-25" or
  "FY 2025". All are mapped to Indian fiscal years (April–March): a date in January–March
  belongs to that year's FY, April–December to the next. So BM25 and the embedder can
  match "FY25" to the table directly.
- **Text chunks** get the same header. A chunk's text rarely names its company or year,
  and without them a TCS attrition paragraph and a Wipro one embed alike.
- **Why the header goes first:** bge-small truncates at 512 tokens (about 2,000 chars). A
  long table then loses its last rows, never its company, year or units. Median document
  sizes are about 600 chars for text and 670–860 for tables.
- **Alternatives:**
  - Embed the Phase 1 summary as is: no document_part, no normalised years, and
    "Table from … page 179" adds noise.
  - Put metadata only in filters, not in the text: filters can't help an unfiltered
    query, and BM25 can't see them.
  - LLM-written contextual descriptions per chunk: costs money and time for 10.3k chunks,
    and is not deterministic. A Phase 5 experiment candidate.

### 28. BM25: one in-memory index, filters as a mask, numbers without commas
- **Chosen:** `rank_bm25.BM25Okapi` over the index text of all reports, rebuilt in memory
  when the retriever loads (a few seconds for 10.3k documents). Filters are applied after
  scoring.
  - Tokens are lowercase words and numbers. Commas between digits are dropped, so Indian
    grouping "2,55,324" and "255324" match; decimals stay whole ("13.3").
  - No stopword list and no stemming.
- **Alternatives:**
  - One index per report: IDF would then shift with the filter, so the same query would
    score differently in each report.
  - Persist the index: not worth it at this size.
  - A search engine (Elasticsearch, Tantivy): another service to run on a laptop with no
    Docker.
- **Why:** numbers are often the query ("headcount 607,979"), and Indian digit grouping
  differs from the grouping a user types. Stopwords and stemming were left out on purpose,
  to be tried if BM25's misses show they matter, rather than added up front.

### 29. Chroma, embeddings computed outside it, re-embedding only what changed
- **Chosen:** a persistent Chroma collection in `data/index/chroma` (gitignored), with
  cosine distance.
  - Embeddings come from sentence-transformers (`BAAI/bge-small-en-v1.5`, normalised) and
    are passed to Chroma explicitly.
  - Queries get BGE's retrieval instruction ("Represent this sentence for searching
    relevant passages: "); passages don't, as the model card specifies.
  - Each document stores a hash of its index text, so a rebuild embeds only new or changed
    documents and deletes removed ones.
  - Chroma's anonymous telemetry is turned off.
- **Alternatives:** Qdrant (needs Docker, which this laptop doesn't have); FAISS (no
  metadata filtering or persistence built in); Chroma's own embedding function (hides
  which model and settings are used).
- **Why:**
  - Chroma runs in-process and stores metadata with each vector, and its `where` clause
    does the company/year filter inside the search. Filtering after the search could
    leave fewer than k results.
  - Keeping the embedder outside the store makes swapping models a one-line change.
  - Hash-based updates matter because ingestion changes usually touch few chunks, while
    embedding the whole corpus is slow. Measured: 10,342 documents in 48 minutes on the
    i3-1005G1 (about 3.6 per second; documents are 600–860 chars). A rebuild with nothing
    changed takes 0 s.
  - **Bug found and fixed:** the first version compared only the text hash, so documents
    whose metadata changed but whose text didn't kept stale metadata. When row groups
    added `row_group` and `parent_chunk_id`, 7,604 documents lacked them. Now metadata-only
    changes are applied with Chroma's `update`, without re-embedding, and a test covers it.

### 30. Hybrid search: reciprocal rank fusion (k = 60) over the top 50 of each
- **Chosen:** BM25 and vector each return their top 50 within the filter, merged with RRF:
  score = Σ 1/(60 + rank).
- **Alternatives:** a weighted sum of normalised scores (needs a weight tuned on the eval
  set, and min-max normalisation is unstable on small result lists); vector only.
- **Why:** BM25 scores and cosine similarities are on unrelated scales, and RRF uses only
  ranks, so there is nothing to tune. The usual k = 60 (Cormack et al., 2009) keeps one
  retriever's first place from outvoting agreement between both.
  - BM25 finds exact figures and terms ("TCV", "attrition 13.3"); vectors find paraphrases
    ("employee strength" for "headcount").
  - 50 candidates per side leave the reranker's 30 a wide enough pool.

### 31. Cross-encoder reranker over the fused top 30
- **Chosen:** `BAAI/bge-reranker-base` (sentence-transformers `CrossEncoder`, max 512
  tokens) rescores the top 30 fused results. The default returns the top 8.
- **Why:** a cross-encoder reads query and passage together, so it can weigh "FY25" or
  "consolidated" in the passage against the question. Two separately computed embeddings
  can't. It is far too slow to run over the corpus, hence the top 30 only.
  - The rescored text is the index text, which includes the context header (27), so the
    reranker also sees company, year, part and units.
- **Alternatives:** no reranker; bge-reranker-large (about 3x slower on CPU); an LLM
  reranker (API cost on every query).
- **Superseded by 36:** too slow on this CPU; the default is now MiniLM over the top 15.

### 32. One config object switches the mode
- **Chosen:** `RetrievalConfig(mode=...)` with `bm25`, `vector`, `hybrid` and
  `hybrid_rerank`, plus candidates, rrf_k, rerank_top and top_k, behind one
  `Retriever.retrieve(query, filters, config)`.
  - Models and indexes load on first use, so a BM25-only run never loads a model.
  - Every part can be passed in, so the tests run with fakes and no downloads.
- **Why:** the eval runs every mode on the same questions with nothing else changed, and
  Phase 4's agent calls the same function.

### 33. Early retrieval eval: one filtered retrieval per (question, report)
- **Chosen:** `eval/retrieval_eval.py`, run over the 25 answerable questions of
  `eval/questions.json`.
  - Each question's sources are grouped by report, and the question is retrieved once per
    report with `{company, fiscal_year}` as the filter. q21 (three companies) therefore
    makes three retrievals. This mirrors the sub-lookups the Phase 4 agent will make.
  - A source is a hit at k when any chunk from its `pdf_page` is in the top k. A question
    is a hit when all its sources are. MRR@10 and median latency per call are also
    reported.
  - A second, unfiltered run over all six reports measures what the filters are worth.
  - The 2 not-found questions have no correct page; they belong to the answer eval.
- **Alternatives:**
  - Unfiltered only: unfair to cross-company questions, since three reports compete for
    10 slots, and that is not how the system will query.
  - Scoring on printed_page: not unique (spreads), and sometimes null.
  - Rewriting questions per report ("TCS revenue FY25" for q21): that is the agent's job.
    Using the raw question here gives a lower bound.
- **Why:** hit rate on the right page is the thing Phase 3 needs: if the page isn't
  retrieved, the answer can't cite it. 38 sources is a small sample, so one source moves
  source hit rate by 2.6 points; differences smaller than that are noise.

### 34. First retrieval results (measured) and what they say
- **Results** (`eval/retrieval_results.md`, 25 questions, 38 sources, filtered per report):

  | Mode | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 | Median latency |
  |---|---|---|---|---|---|
  | bm25 | 24% | 34% | 36% | 0.17 | 52 ms |
  | vector | 34% | 47% | 48% | 0.24 | 65 ms |
  | hybrid | 39% | 53% | 56% | 0.28 | 118 ms |
  | hybrid_rerank | 45% | 58% | 60% | 0.35 | 33.7 s |

  Unfiltered, hit@10 drops to 24 / 34 / 42 / 45%, so the filters are worth 10–13 points.
- **What holds up:**
  - Each step adds: hybrid beats both single retrievers, and the reranker adds 5 points
    at both k.
  - Lookups are mostly solved: 83% hit@5 with vector or with the reranker.
- **Where it fails:**
  1. **Cross-company questions: 0–17% hit@5.** The raw question names three companies,
     so within one report's filter it matches text about comparisons, not that report's
     figure. Expected: the Phase 4 agent will issue one sub-query per company ("TCS
     revenue from operations FY25"). The raw question is a lower bound.
  2. **Long multi-metric tables.** The TCS 10-year trend table (q03, q17, q23) and the
     Infosys headcount page (q11) are never in the top 10. The answer is one row near
     the bottom of a long document: past bge-small's 512 tokens, and penalised by BM25's
     length normalisation. Likely fix: split long tables into row groups of about 10–15
     rows, each repeating the context header and columns.
  3. **Reranker latency.** 34 s per call (30 pairs × up to 512 tokens, bge-reranker-base
     on a 2-core CPU) is too slow for an interactive app. Options, to be measured:
     rerank the top 10–15 instead of 30, max_length 256, or a smaller cross-encoder.
- **Sample size:** with 38 sources, one source is 2.6 points, so differences under about
  5 points (e.g. per question type, with 7 sources each) are noise.

### 35. Long tables split into row groups for the index
- **Problem found (34):** the answer to q03, q17 and q23 is one row ("Headcount
  (including subsidiaries)") near the bottom of TCS's 10-year trend table. That puts it
  past bge-small's 512 tokens, and BM25 marks the long document down for its length.
- **Chosen:** a table with more than 15 rows becomes several index documents of at most
  12 rows, split as evenly as possible.
  - Every group repeats the context header, a title line ("Table: Performance Trend - 10
    years (rows 25-36 of 36)"), units, years and column names.
  - Group ids are `<chunk id>_g<n>`. Each keeps the table's `pdf_page` and
    `printed_page`, so citations are unchanged, and links back through `table_id` and
    `parent_chunk_id`.
  - Every table document, split or not, now has the `Table:` title line, using the
    caption or else the section.
  - The stored table (data/processed) is unchanged; the agent's `get_table(id)` returns
    the whole table.
- **Size:** 486 of 2,770 tables are split, into 1,320 groups, making 11,176 documents.
  Re-embedding the changed ones took 14 minutes (3,572 documents).
- **"10–15 rows" can't hold for every table:** a 16–19-row table can only be two groups of
  8–10. Groups are capped at 12 rows rather than 15, because wide tables (TCS's 13 year
  columns) reach about 100 chars a row, and 15 such rows plus the header come near 512
  tokens.
- **Alternatives:**
  - Keep the whole table as well as the groups: duplicate hits fill the top k with one
    table.
  - Split by token count: more exact, but group boundaries would move with every change
    to the header.
  - A bigger-context embedder: slower on this CPU, and BM25's length penalty would
    remain.
- **Result:** a partial fix. BM25 now ranks the TCS headcount group first for q03 (it
  was not in the top 10), but vector search and the reranker still miss it, and q11
  (Infosys p.37) is still missed by every mode. On the old 27-question set, hybrid hit@10
  went from 53% to 50% (one source; noise). The row text "Headcount (including
  subsidiaries)" next to 10 columns of numbers embeds poorly whatever the group size.

### 36. Reranker: MiniLM-L-6 over the fused top 15, 256 tokens (default)
- **Target:** under 2 s per retrieval call, for the app.
- **Measured** (old 27-question set, 38 sources, agent-style, filtered; before 38):

  | Option | Source hit@5 | Source hit@10 | MRR@10 | Median | p90 |
  |---|---|---|---|---|---|
  | hybrid, no reranker | 37% | 47% | 0.26 | 145 ms | 196 ms |
  | bge-reranker-base, top 30, 512 tokens | 39% | 50% | 0.28 | 35.7 s | 51.9 s |
  | bge-reranker-base, top 15, 512 | 39% | 47% | 0.27 | 14.3 s | 19.0 s |
  | bge-reranker-base, top 15, 256 | 34% | 45% | 0.26 | 7.4 s | 14.4 s |
  | MiniLM-L-6, top 30, 256 | 39% | 47% | 0.26 | 2.9 s | 3.4 s |
  | MiniLM-L-6, top 15, 256 | 37% | 50% | 0.27 | 1.4 s | 1.5 s |

  On the 61-question set (39), MiniLM top 15/256: median 1.6 s, p90 2.1 s.
- **Chosen:** `cross-encoder/ms-marco-MiniLM-L-6-v2`, rescoring the top 15, passages cut at
  256 tokens. It is the only option under 2 s, and on 38 sources every option is within
  2 sources of the others, so bge's accuracy edge is not measurable here.
  - Latency scales with pairs × tokens: halving both gives about 4x. MiniLM (6 layers,
    384 wide) is about 5x faster than bge-reranker-base (12 layers, 768 wide) at the
    same settings: 1.4 s vs 7.4 s for top 15/256.
  - 256 tokens is enough because the context header, title, units and columns come
    first (27, 35), and row groups keep table documents short.
- **The bge rows were not re-run on the 61-question set:** about 3 hours of CPU for an
  option already ruled out on latency.
- **Honest caveat:** on raw questions the reranker adds nothing over hybrid (57% vs 58%
  hit@10); its gain comes from the per-company cross-company queries (37).
- **Alternatives:** bge-reranker-base on a GPU or a hosted reranker API (cost and
  latency per query); no reranker (hybrid alone is 154 ms and nearly as good);
  MiniLM-L-12 (2x slower, not measured).

### 37. Cross-company eval: raw questions and per-company queries, both reported
- **Chosen:** each cross-company question is scored twice. Once as written, filtered to
  each company's report. Once with the company list rewritten to the one company being
  looked up, by a fixed regex ("Infosys, TCS and Wipro", "the three companies", "Which
  company" become "TCS"). The second is the stand-in for the Phase 4 agent's
  sub-queries. Headline numbers use it, and the raw numbers are reported beside them.
- **Why:** the agent will split these questions anyway, so the raw numbers understate
  the system. But the rewrite is not the agent's real (LLM-written) sub-query, so the
  per-company numbers alone would overstate it. The README will show both.
- **Measured** (61-question set, 8 questions, 27 sources):

  | Config | Raw hit@5 | Raw hit@10 | Per-company hit@5 | Per-company hit@10 |
  |---|---|---|---|---|
  | hybrid | 22% | 33% | 22% | 30% |
  | MiniLM rerank | 26% | 30% | 30% | 41% |

  The rewrite only helps with the reranker: a plain one-company question gives the
  cross-encoder a cleaner target. Even then 59% of cross-company sources are missed in
  the top 10, mostly consolidated P&L pages (TCS p.182, Infosys p.276, Wipro p.272).
- **Alternatives:** hand-written sub-queries (would test my wording, not the system); an
  LLM rewrite now (pulls Phase 4 forward and adds API calls to every eval run).
- **The rewrite refuses** a question it can't change (a test checks every cross-company
  question in the set), so a new phrasing can't silently fall back to the raw question.

### 38. One row group per table in the results
- **Chosen:** after fusion and before reranking, only the best-ranked document of each
  `parent_chunk_id` is kept (`one_per_table`, on by default, switchable in the config).
- **Why:** row groups (35) let one long table take several of the top 10 places, for
  example Wipro FY25 p.275 and p.276 with two groups each for q10. Each group
  carries the same page, so the extra ones add no new page to cite and push other pages
  out. Before reranking, so the cross-encoder's 15 slots go to 15 different tables.
- **Measured:** vector hit@10 48% vs 46% with all groups; hybrid unchanged (57%). A
  small effect, within noise. Kept because it costs nothing and gives the answer step
  more distinct sources.
- **Cost:** if the best group isn't the one holding the needed row, the others are
  dropped. The agent's `get_table(id)` returns the whole table, so the row is still
  reachable.
- **Alternatives:** keep all groups (measured above); merge the groups back into one
  document before returning (long passages again, for the reranker and the prompt).

### 39. Final Phase 2 retrieval results (61-question set)
- **Eval set:** 61 hand-checked questions (q28–q61 added), 57 with source pages, 84
  sources. One source is 1.2 points.
- **Results** (`eval/retrieval_results.md`, agent-style, filtered):

  | Config | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 | Median latency |
  |---|---|---|---|---|---|
  | bm25 | 36% | 44% | 46% | 0.23 | 59 ms |
  | vector | 32% | 48% | 49% | 0.26 | 91 ms |
  | hybrid | 45% | 57% | 60% | 0.35 | 154 ms |
  | hybrid + MiniLM rerank (default) | 48% | 61% | 61% | 0.36 | 1.6 s |

  Unfiltered hit@10: 31 / 38 / 40 / 40%, so the company/year filters are worth 10–21
  points.
- **By type, hit@5, default config:** lookup 59%, cross-year 55%, calculation 50%,
  cross-company 30%.
- **Known misses for Phase 3 and 4:** consolidated P&L pages in cross-company questions
  (37); the TCS 10-year trend row and the Infosys headcount page (35); q09, q30, q32, q34
  and q42, missed by every mode.

## Phase 3: Answer generation

### 40. Free-tier LLMs: Groq gpt-oss-120b, Gemini Flash as fallback
- **Chosen:** no paid APIs.
  - Main provider: Groq, `openai/gpt-oss-120b`, with `reasoning_effort: low`.
  - Fallback: Google Gemini, `gemini-3.8-flash`, pinned rather than the moving
    `gemini-flash-latest` alias, so results stay reproducible.
  - Both sit behind one client (`llm/`), which handles retries, fallback and a disk cache.
- **Llama 3.3 70B, the first choice, is gone from Groq.**
  - Checked 2026-12-24: `llama-3.3-70b-versatile` is not in this key's model list, and a
    call returns 404 `model_not_found`.
  - The Groq chat models left are gpt-oss-120b, gpt-oss-20b and qwen3.8-27b. The largest
    was taken, because reading the right cell of a financial table is the hard part.
- **Free-tier limits, measured on this key on 2026-12-24** (neither docs page lists these
  models):
  - **Groq**, from the `x-ratelimit-*` response headers: **100 requests per day and 8,000
    tokens per minute**, per model, the same for all three models.
    - Groq documents `-requests` as per day and `-tokens` as per minute.
    - A 429 carries `retry-after` in seconds.
  - **Gemini** returns no limit headers. Google's docs say limits are "viewed in Google AI
    Studio", applied per project, and that daily quotas reset at midnight Pacific time.
    - The 429 body gives the number: **20 generate-content requests per day, per model**
      (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, `quotaValue: "20"`).
    - Failed requests count too. The quota ran out after about 20 calls to
      `gemini-3.8-flash`, of which only ~5 succeeded; the rest were 503 "high demand" and
      one 400.
    - It is slow:
      - 45–112 s for a 20-token prompt on gemini-3.5/3.8-flash, even with no thinking
        tokens used.
      - 503s come in runs.
      - `thinkingLevel: minimal` is rejected by 3.8-flash, so `low` is used. With
        thinking on, the thinking tokens had used up a 16-token output budget.
- **What these limits mean:**
  - Gemini (20 a day, slow) is only an emergency fallback for the interactive CLI.
  - One eval run (61 questions) fits in Groq's 100 a day only if little else uses the
    quota that day.
  - Groq's quotas are per model, so the text-answer grader runs on Groq
    `qwen/qwen3.8-27b`, which has its own 100 a day. It is also a different model family
    from the answerer, which reduces self-preference in grading. The plan was to grade on
    Gemini; at 20 requests a day that would not even cover the 14 text questions plus
    development.
  - Development runs against fakes in the tests. The real smoke test (`python -m
    llm.smoke`) sends one short prompt per provider (a few hundred tokens), and its answer
    is cached, so repeating it costs nothing.
  - The disk cache means each question is paid for once.
- **Alternatives:** GPT-4o-mini (paid, the original plan); local Llama via Ollama (a 70B
  model doesn't fit in 7.8 GB, and an 8B model on this CPU takes minutes per answer);
  OpenRouter free models (shifting model list, lower limits).

### 41. One LLM client: plain HTTP, retries by error type, disk cache, single-provider evals
- **Chosen:** `llm/client.py`, about 250 lines, using `httpx` directly with no SDKs.
  - Groq uses its OpenAI-compatible chat endpoint.
  - Gemini uses its native `generateContent` endpoint, because only the native one exposes
    the thinking setting. The OpenAI-compatible endpoint also timed out (60 s) on the first
    test.
  - Callers see one call, `LLM(providers=...).complete(messages, json_mode=...)`, which
    returns text, provider, model, usage, whether it was cached, and seconds taken.
- **Errors are handled by type:**
  - A 429 with a short wait (≤ 30 s, e.g. Groq's 8k tokens per minute) sleeps for
    `retry-after` and retries the same provider.
  - A 429 with a daily quota, or a long wait, goes to the next provider. The quota is
    detected from "per day" in the body or a wait over 30 s.
  - 5xx errors and timeouts back off 5 s, then 10 s, then go to the next provider. Only 2
    retries, because Gemini counts failed requests against its 20 a day.
  - Any other 4xx raises at once: retrying a bad request only spends quota.
- **Single provider for reported evals:** `LLM(providers=("groq",))` never falls back.
  When the quota is spent it raises `RateLimitExhausted`; the eval stops, and the next
  day's run picks up from the cache. Every reported number then comes from one model. A
  mid-run switch to Gemini would make the results a mix of two models that can't be told
  apart in the table.
- **Disk cache:** one JSON file per request in `data/cache/llm/`, written to `.tmp` and
  then renamed.
  - The key is a hash of the messages, temperature, max_tokens, JSON mode and the provider
    chain, not the provider that answered. Keyed on the answering provider, a fallback
    answer would be stored under Gemini, every re-run would try Groq first, miss, and
    spend a request.
  - Each entry records the provider and model that actually answered.
  - `CACHE_VERSION` is bumped if the request format changes.
- **Keys** go only in headers (Gemini's `x-goog-api-key`, not its `?key=` URL form), so
  they can't leak through an exception that prints the URL. Error bodies are redacted
  before they are raised. A test checks both.
- **Temperature 0** everywhere, so a cached run and a fresh run are comparable.
- **Alternatives:** the `groq` and `google-genai` SDKs (two dependencies, each with its own
  retry behaviour to work around); LiteLLM (a large dependency for two providers);
  `tenacity` for retries (installed, but the policy differs by error type, so it would save
  little).

### 42. Answers: per-report lookups, numbered sources, citations resolved in code
- **Lookups without an LLM** (`answer/query.py`):
  - Company names (with aliases) and fiscal years ("FY25", "2024-25", "fiscal 2025",
    "March 31, 2025", reusing the Phase 2 year parser) are read from the question.
  - One filtered retrieval runs per (company, year) report: the same shape the retrieval
    eval measured (33), with the default hybrid + MiniLM config.
  - With several companies, the question is rewritten per company (37). That rewrite moved
    from `eval/` to `retrieval/rewrite.py`, so the product and the eval share it.
  - No company named means all three. That covers "which of the three companies", and
    questions about unknown companies, which the model should refuse.
  - A year with no report of its own uses the next year's report, which prints it as the
    comparative column (FY23 → FY24). A year after the corpus (FY26) gives no lookup.
  - The Phase 4 agent replaces this with LLM-planned sub-queries. This is the
    deterministic baseline.
- **Source budget:** 12 passages in total (~3k prompt tokens, under Groq's 8k tokens a
  minute). That is 8 for one report, 6 each for two, and 4 each for three.
  - Passages are interleaved by rank across reports, so a cap never drops one report's
    best passage.
  - Passages are the index text (27), so each starts with company, year, part, section
    and, for tables, units and columns.
- **The model never writes a page number:**
  - Sources are numbered `[S1]…[Sn]`, and the model cites markers.
  - `answer/citations.py` maps each marker to `Company FY, p. N` (`pp. 42-43` for a
    spread, `PDF p. N` when printed_page is null), plus `pdf_page` for the link.
  - Markers naming no source are dropped from the text and counted.
  - Effect: a wrong page can only come from citing the wrong passage, never from a made-up
    number. That is checkable, because the eval scores cited pages against the source
    pages.
- **JSON output:** `answer`, `value`, `unit`, `not_found`. The headline number comes as its
  own field, so the eval grades the number itself, not a regex over prose. JSON mode is on
  in both providers.
- **"Not found in the reports"** comes from two places, and the text is always exactly that:
  1. No lookup at all, i.e. the question asks about a year the corpus doesn't cover (q25,
     q61). No LLM call.
  2. The model sets `not_found` when the sources don't hold the answer.
- **No reranker-score floor (measured):**
  - Top MiniLM scores for the not-found questions that reach retrieval: 3.48 (HCLTech) and
    2.56 (Accenture).
  - Answerable questions go as low as 1.23 (q54), 2.25 (q23) and 2.53 (q17); the median is
    6.66.
  - A floor that refused the not-found two would also refuse 2–3 answerable ones, so the
    refusal is left to the model.
- **Prompt rules found on real output:**
  - TCS's font prints ₹ as a backtick, and the model copied "`2,55,324". The prompt now
    says to write INR.
  - Consolidated is preferred unless standalone is asked.
  - Check the year column: tables show the previous year beside the current one.
- **Arithmetic is the LLM's in Phase 3,** on purpose. This is the "basic RAG" baseline that
  the Phase 4 calculate tool must beat.
- **Alternatives:** an unfiltered single retrieval (10–21 points worse hit@10, 39); letting
  the model write citations as text (unverifiable, and it can invent pages); a score floor
  (above).

### 43. Answer eval: scoring, and the first results (measured)
- **Scoring** (`eval/answer_eval.py`):
  - **Numeric:** correct within 1%, on the `value` field. Currency scales are converted
    (crore / lakh / million / billion); the sign counts.
  - **Text** (14 questions): graded by Groq qwen3.8-27b with a fixed rubric. All key facts,
    names and the order must match; extra detail is fine; a refusal is wrong.
  - **Not-found** (4): correct only when refused.
  - **Also reported:** false refusals, citation hit (the reference pdf_page is among the
    cited pages), whether the reference page reached the prompt at all, and latency.
  - **One provider per run:** no fallback, and partial runs write nothing. A spent quota
    stops the run, and a rerun continues from the cache.
- **Results** (`eval/answer_results.md`, Groq gpt-oss-120b, 61 questions, one question = 1.6
  points):

  | Metric | Result |
  |---|---|
  | Overall | 43/61 (70%) |
  | Numeric within 1% / text / not-found | 32/43 / 7/14 / 4/4 |
  | False refusals | 13/57 |
  | Reference page in prompt / cited | 60% / 39% of sources |
  | Median latency | 3.6 s (retrieval 1.2 s, LLM 0.7 s) |
  | By type | lookup 81%, calculation 78%, cross-year 38%, cross-company 38% |

- **What the 18 misses are:**
  - **Retrieval, not generation, is the main limit.**
    - 9 of the 13 false refusals had the reference page partly or wholly missing from the
      prompt: q03, q10, q11, q17, q18, q24, q42 and q57 entirely, q16 and q51 in part. They
      are mostly the known misses from 39 (TCS 10-year trend row, Infosys headcount page,
      consolidated P&L pages in multi-report questions).
    - The model refusing there instead of guessing is the behaviour wanted. The 4 not-found
      questions were all refused too.
  - **Refused with the page in the prompt:** q12 and q54 (attrition), and q58 with 2 of 3
    pages present.
  - **Wrong answers (5):**
    - q27 fell into the trap the eval set notes: the FY24 lookup brought in the FY24
      report's pre-bonus EPS (20.89), and the model used it, giving −39.9% instead of
      +20.31%. The per-report lookup (42) made this possible.
    - q20 and q56 took a different Wipro revenue figure (−0.78% and −2.3% vs −0.75%).
    - q23 named the wrong company with the largest headcount.
    - q47 gave "AI-first" instead of "ai360".
  - **Cross-year and cross-company (38% each)** are where Phase 4's sub-queries, `get_table`
    and the calculator should help. Calculation questions were 7/9 with the LLM doing the
    arithmetic: the baseline the calculator has to beat.
- **The citation-hit number understates citation quality.** Many correct answers cite a
  different page that prints the same figure. For example, TCS revenue is cited to the
  directors' report (p. 68), not the P&L (p. 179). The metric counts only the eval set's
  page. A check that each cited passage actually contains the cited figure is a Phase 5
  item.
- **A parser bug found by the run:**
  - The model sometimes writes `[ S1 ]` or puts a formula inside the brackets:
    `[(12.56-20.89)/20.89 × 100, S7, S6]`. 3 answers lost their citations this way.
  - The parser now takes every `S<n>` inside any bracket group and keeps the other text in
    parentheses.
  - Rescored from the cache with zero new requests: uncited answers went from 3 to 0, and
    citation hit from 37% to 39%.
- **Quota used:** 59 gpt-oss-120b requests (2 questions were refused before the LLM) and 14
  qwen grader requests; prompts ~1.6k tokens. A rerun costs nothing.

## Phase 4: Agent

### 44. Calculator: an AST whitelist, with currency scales converted before evaluating
- **Chosen:** `agent/calculator.py`. `calculate(expression, {name: (value, unit)},
  result_unit)` parses the expression with `ast` and evaluates only:
  - numbers and variable names;
  - `+ - * / **`, with the exponent capped at 10;
  - unary minus and plus;
  - calls to `abs`, `round`, `min`, `max` and `pct_change(new, old)`.

  Everything else is rejected before evaluation: attributes, subscripts, strings,
  keywords, lambdas, comprehensions, conditionals and booleans. Tests cover
  `__import__`, `a.__class__`, `2 ** 1000` and more. There is no `eval`.
- **Units:** amounts with a currency scale ("INR crore", "INR million", "USD billion",
  "₹ in million") are converted to rupees or dollars first. A currency `result_unit` is
  converted back from the base unit.
  - So revenue in crore over headcount, with `result_unit="INR lakh"`, gives lakh per
    employee (q51: 42.0).
  - Wipro's INR million and TCS's INR crore can be compared directly.
  - Mixing INR and USD in one expression is an error, not a silent wrong number.
- **Why not full unit algebra** (e.g. `pint`): the questions only need scale conversion.
  Percentages, headcounts and per-share amounts pass through unchanged, and the expression
  states `* 100` for a percentage. A dimension system would be more code than the eval needs.
- **Alternatives:** `numexpr` or `simpleeval` (dependencies with a larger surface than
  about 60 lines of whitelist); letting the LLM do the arithmetic (the Phase 3 baseline,
  which this replaces).

### 45. Basis and restated figures chosen in code, not by the LLM
- **Chosen:** the extract step returns *every* candidate value it sees, each with its unit,
  basis (consolidated, standalone, segment, other) and source passage. `agent/resolve.py`
  then picks one per variable by two fixed rules:
  1. **Basis.** The basis the plan asked for wins: consolidated, unless the question says
     standalone. If the other basis was also found, a note carries its value and citation,
     so the answer can mention it. If only the other basis was found, it is used and
     flagged.
  2. **Restated figures.** For the same figure and period from two reports, the later
     report wins: a prior-year figure as the comparative column of the next report. If the
     two differ by more than 0.5%, after unit scaling, so INR crore and INR million
     compare, a note gives both. The answer then says the figure was restated. This is q27:
     FY24 EPS was 20.89 in the FY24 report and 10.44 in FY25's, after the 1:1 bonus issue.
- **Why in code:** the rule is the same every time and testable without an API call. An
  LLM asked to "prefer restated figures" might or might not notice two candidates in a long
  prompt. The LLM only has to report what each passage says, which it is good at, and say
  which basis the passage states.
- **Why a prior-year figure is looked up in both reports:** the next report's comparative
  is the restated one, but the variable's own report is where a non-financial figure
  (headcount, attrition) is most likely printed. Looking in both costs retrieval time
  (about 1.5 s), not LLM requests.
- **`get_table(id)`** returns the stored table plus up to 3 continuation parts (14), one
  passage per part, so each keeps its own page for citations.
- **Alternatives:** always use the variable's own report (q27's trap); always the later
  report, with no note (silently hides restatements, which the answer should explain).

### 46. The agent: a fixed plan-and-execute pipeline, not LangGraph
- **Chosen:** `agent/agent.py`, run as plan → retrieve → extract (→ one retry) → resolve →
  calculate → compose.
  - The LLM plans the variables and formulas, reads values, and writes the answer.
  - Code runs the lookups, checks values, applies the basis and restated rules (45), and
    does all the arithmetic (44).
  - It costs 2 LLM requests for a plain lookup, 3 with a calculation or a note to explain,
    and +1 for a missing value or a broken plan.
- **Why not LangGraph or a tool-calling loop:**
  - Groq's free tier allows 100 requests a day (40). A loop that calls the model after
    every tool result costs 4–8 per question, so 3–5 days per eval run.
  - The question types here have a known shape (read N figures, maybe combine them), so a
    fixed pipeline loses little.
  - LangGraph's cycles, checkpointing and model-chosen tools would go unused, and it is one
    more dependency to explain.
  - CLAUDE.md's "Agent: LangGraph" is updated to match.
- **Steps and why:**
  1. **Plan** (JSON): variables (company, period, metric, basis, query) and calculations
     over them.
     - Validated in code: each expression parses and uses only known names. A broken plan
       gets one re-plan with the error spelled out. First real case: the planner wrote a
       figure as a calculation `"<placeholder>"`.
     - Not covered by the reports → refuse after 1 request.
     - The prompt has one worked example on a made-up company, not an eval question.
  2. **Retrieve:** one filtered lookup per variable and report. A prior-year figure is also
     looked up in the next report (45). 18 passages at most (~4.5k tokens), 2–5 per lookup.
  3. **Extract:** every candidate value with unit, basis and passage number.
     - Each variable is told which reports to look in, including "comparative column of
       the FY25 report".
     - Without that, the model reported only the FY24 report's 20.89 for q27 and missed the
       restated 10.44 next to it.
  4. **Verify in code (new):** each value must be printed in the passage it cites (numbers
     compared without commas).
     - If not, the citation moves to the first passage that prints it; a value printed
       nowhere is kept but marked unverified, and verified values win.
     - Found on q27: the model gave the FY24 report's 20.89 but cited the FY25 report's
       passage. Since the restated rule depends on which report a value came from, the
       model's attribution can't be trusted for that.
  5. **Retry once** when a value is missing: `get_table(id)` when the extract step names a
     table shown only in part, or a new query.
  6. **Calculate** in code; expressions that fail are logged and skipped, never evaluated
     another way.
  7. **Compose**, skipped for plain lookups, where the extract step already wrote the
     answer.
     - Code adds a computed ranking line when 2+ results share a unit, and the answer
       lists every company's figure in that order.
     - Code appends the restated and basis notes when the answer leaves them out (the
       model ignored the prompt rule on q27). They are written from the stored values and
       markers, so they can't be dropped or misquoted.
- **The Wipro revenue cause (q20, q56), and the fix:**
  - Not Ind AS vs IFRS, and not revenue vs total income.
    - q20's −0.78% came from the management-discussion table (FY25 p. 38), whose "Revenue"
      is segment revenue including exchange-rate effects (890,916 vs 897,943). Its footnote
      gives the income-statement revenue, 890,884 vs 897,603, which is −0.75%.
    - q56's "−2.3%" was IT Services revenue in constant currency, from the CEO letter.
  - In both, the consolidated P&L (FY25 PDF p. 272) was not retrieved for the question as
    written: not in the top 15 for BM25 or the reranker. Worded like the statement ("Wipro
    revenue from operations FY25 consolidated statement of profit and loss"), it ranks
    first in every mode.
  - So the planner words queries after the statement for headline figures, and the extract
    step labels segment and constant-currency figures `segment`, below `consolidated`.
  - With the agent, q20 gives −0.75%, citing exactly the reference pages (FY24 p. 257,
    FY25 p. 286).
- **BM25's top hit kept in the agent's retrieval** (`keep_bm25_top=1`, a new config switch):
  - TCS's headcount row (q51, FY25 p. 96) is BM25's #1 for the agent's query, but the
    MiniLM reranker, trained on web passages, puts it 14th–15th. With only 2–5 passages per
    lookup it was lost.
  - The switch puts BM25's top document into the results, in place of the last one, if it
    is missing.
  - Retrieval eval (61 questions, raw questions, which is a weaker test than the agent's
    worded queries): hit@5 48% both ways, hit@10 61% → 62%, no losses in any section.
  - Used by the agent only; the Phase 3 baseline is unchanged.
- **Grader fix found while developing:** "INR per employee" (no scale word) was not
  converted to the reference's "INR lakh". Same-currency units now convert with a missing
  scale counting as 1 (4,199,550 INR = 42.0 INR lakh). The Phase 3 answers are regraded
  from the cache with the same rule before the comparison.
- **Development set:** q27, q20, q51, q56, about 22 requests. All four correct after the
  fixes above.
- **Alternatives:** LangGraph ReAct (quota above); asking the model for restated and basis
  choices (unverifiable, and it ignored the instruction once); a re-plan on every failure
  (costs requests on questions that were fine).

### 47. Text inside pictures was dropped at ingestion (found from q07); now kept
- **Problem:** q07 asks who signed TCS's FY25 CEO letter. `pdftotext` finds "K Krithivasan"
  on PDF p. 14, but no chunk had it.
  - Docling does extract it, as a `caption`: "Best regards, K Krithivasan Chief Executive
    Officer and Managing Director".
  - But Docling put it under the signature image (`#/pictures/69`), and docling-core's
    `iterate_items()` skips picture children by default (`traverse_pictures=False`).
  - Our signatory and signature-block rules (14a, 22) were not the cause. They act only on
    headings and on tables with no amounts, never on body text.
- **Fix:** `docling_to_elements` walks with `traverse_pictures=True`.
  - Text, captions and footnotes inside pictures become text elements.
  - A heading inside a picture is the graphic's title, so it is kept as text and never
    starts a section.
  - Page headers and footers inside pictures are handled as everywhere else.
- **Effect** (rebuilt from the Docling cache, compared with the previous output):

  | Report | Chunks before → after | New or changed chunk texts | Pages changed | Chars added |
  |---|---|---|---|---|
  | Infosys FY24 | 1,621 → 1,635 | 60 | 38 | 11,771 |
  | Infosys FY25 | 1,657 → 1,675 | 61 | 37 | 11,180 |
  | TCS FY24 | 1,399 → 1,406 | 47 | 37 | 11,301 |
  | TCS FY25 | 1,404 → 1,408 | 57 | 39 | 6,779 |
  | Wipro FY24 | 2,087 → 2,098 | 35 | 30 | 9,534 |
  | Wipro FY25 | 2,174 → 2,189 | 40 | 26 | 11,252 |
  | **Total** | **10,342 → 10,411** | **300** | **207** | **61,817** |

  - Tables are identical in every report.
  - No section name was lost. Some new ones appear ("Free cash flows", "Board
    committees"): body headings followed only by a graphic, whose chunk used to be under
    100 characters and so merged into the next one (15). The graphic's text now fills it.
  - The signature is now in the "Dear Shareholders," chunk on TCS FY25 p. 14.
- **What was recovered:** people with their roles ("Jayesh Sanghrajka Chief Financial
  Officer", "Salil Parekh CEO and MD"), letter sign-offs, committee memberships, and
  infographic labels and figures.
- **Risk:** chart text comes without its structure. Infosys FY25 p. 23's "Free cash flows"
  chunk holds the FCF figures (20,443 / 23,865 / 34,549) but also another chart's figures
  (5,92,394 …), with no labels to tell them apart. The agent's value check (46) only
  confirms a number is printed in the passage, not what it measures. A possible later fix
  is to tag picture text in the index ("Chart text:") so the extract step treats it with
  care.
- **Known cost: positional chunk ids.** Ids are `<report>_<sequence number>`, so one
  inserted chunk shifts every later id in that report. The incremental index update (29),
  keyed on id, then re-embeds nearly all documents: about 45 minutes here for a 0.7%
  change in chunks. Content-based ids (a hash of page and text) would re-embed only the
  300 changed ones. Done next, in 48.
- **Retrieval after the rebuild** (61-question set, agent-style, filtered; 84 sources, so one
  source is 1.2 points):

  | Config | Hit@5 before → after | Hit@10 before → after | MRR@10 |
  |---|---|---|---|
  | hybrid | 45% → 46% | 57% → 60% | 0.35 → 0.35 |
  | hybrid + MiniLM rerank (default) | 48% → 45% | 61% → 60% | 0.36 → 0.34 |
  | + BM25 top 1 (agent) | 48% → 45% | 62% → 60% | 0.36 → 0.34 |

  - All moves are within noise; about 3 sources changed rank across the 5/10 cut-offs.
    - Gains: q10's Wipro P&L (p. 272) is now found (hybrid 6th, rerank 7th), and q59
      moves up.
    - Losses: q57's Infosys P&L drops out of the reranker's top 10, and q14 slips from
      10th to outside it.
  - The q07 signature chunk is retrieved first by every config, and second for the agent's
    query.
  - `eval/retrieval_results.md` is left as the Phase 2 record. These numbers are from the
    rebuilt index.
- **Effect on the LLM evals:** the cached Phase 3 and Phase 4 answers were made against the
  old index. Questions whose retrieved passages change will miss the cache and need new
  requests. For a fair comparison, both systems must be rerun on the new index.

### 48. Content-based chunk ids
- **Chosen:** `<Company>_<FY>_p<pdf page>_<10 hex chars of SHA-1 of type + text>`, e.g.
  `TCS_FY25_p0014_…`.
  - Identical text on the same page gets `_2`, `_3` in reading order: 7 chunks across the
    six reports.
  - Row groups keep `<chunk id>_g<n>`.
- **Why:** with positional ids (`TCS_FY25_00123`), one chunk inserted early in a report
  renumbered every later chunk.
  - The index update (29) is keyed on id, so the picture-text fix (47) re-embedded 10,918
    documents (33 minutes) for 300 changed chunks.
  - Now a chunk keeps its id unless its own text changes, so a future ingestion fix
    re-embeds only what it changed.
  - The page is in the id for readability: an id says where to look.
- **Not in the hash:** section, document_part and printed page. A change to those keeps the
  id but changes the index text, whose hash (29) triggers a re-embed of that document
  alone, or a metadata-only update.
- **LLM cache unaffected:**
  - Chunk ids never reach a prompt. Phase 3's passage header is company, year and page
    label plus the index text; the agent's adds `table_id`. The index text (27) holds no
    ids.
  - So the cached answers stay valid as long as retrieval returns the same passages in
    the same order.
- **Checked:** after the rebuild, every report's chunks (apart from the id) and tables are
  identical to before. A second index build is a no-op (0 embedded, 11,245 unchanged).
- **But retrieval did not come back identical, and the id change is not the cause.**
  - Agent-style hit@10 moved: hybrid 60% → 61%, MiniLM rerank 60% → 58%, +BM25 top 1
    60% → 60%. About 19 summary lines differ, each by 1–3 sources.
  - The cause is Chroma's HNSW index, which is approximate.
  - Measured on 20 eval questions, over the same stored embeddings: Chroma's top 50 shares
    49.0 of 50 documents with exact cosine search on average, and 44 for q10.
  - Which documents it misses depends on how the graph was built. The previous index grew
    by inserts and deletes; this one was built fresh in a new order.
  - So rebuilding the index changes retrieval a little, and with it the LLM prompts, even
    when no text changes. Fixed in 49: exact search.
- **Table ids stay positional** (`<Company>_<FY>_T0042`). They do appear in the agent's
  prompts (`| table_id: …`, so the extract step can ask for `get_table`).
  - Changing them now would change those prompts and lose the cached agent answers.
  - The picture fix left every table unchanged, so they have not shifted.
  - Risk: a future fix that adds or removes a table shifts later table ids. That changes
    agent prompts (cache misses), but not embeddings: table_id is metadata only.
  - If that happens, make table ids content-based in the same change.
- **One-off cost:** every id changed once, so the index was re-embedded in full once.
- **Alternatives:** a hash of text only (the same boilerplate on many pages would collide
  far more often); UUIDs stored on first ingest (stable, but a rebuild from the Docling
  cache would have to look up the old ones).

### 49. Exact vector search in numpy; Chroma only stores
- **Chosen:** `VectorIndex.search` no longer queries Chroma's HNSW graph.
  - On first search it loads every stored vector into one float32 matrix (11,245 × 384,
    about 17 MB), with rows in id order.
  - It scores the query against every row passing the filter (cached per filter) and
    returns the top k, with equal scores ordered by id.
  - Chroma still stores vectors, text and metadata, and still drives the incremental
    build (29, 48). The matrix is reloaded after a build.
- **Why:**
  - HNSW is approximate, and its misses depend on how the graph was built (48). Its top 50
    shared 49.0 of 50 documents with exact search on average, and 44 for q10.
  - So a rebuild with no text change moved hit@10 by 1–3 sources and would have changed
    LLM prompts, invalidating cached answers and making runs on different builds
    incomparable.
  - At about 2,000 vectors per report filter, exact search costs a few milliseconds.
- **Measured** (61-question set, agent-style, filtered; one source = 1.2 points):

  | Config | HNSW (same embeddings) hit@5 / hit@10 | Exact hit@5 / hit@10 | Exact MRR@10 | Exact median latency |
  |---|---|---|---|---|
  | vector | – | 32% / 46% | 0.22 | 37 ms (HNSW: ~90 ms) |
  | hybrid | 49% / 61% | 51% / 63% | 0.38 | 100 ms |
  | hybrid + MiniLM rerank (default) | 45% / 58% | 46% / 61% | 0.35 | 1.25 s |
  | + BM25 top 1 (agent) | 45% / 60% | 46% / 62% | 0.35 | 1.35 s |

  - Raw questions, hit@10: vector 49%, hybrid 61%, rerank 57%, +BM25 58%.
  - Cross-company per-company hit@10: rerank 41%. Unfiltered hit@10: hybrid and rerank 43%.
  - Exact search is 1–3 sources better than HNSW on the same embeddings, and faster at this
    size.
- **Reproducibility check:**
  1. Eval on the current index (build A).
  2. Index directory moved aside, and a fresh index built from scratch (build B: all
     11,245 documents re-embedded, 32 min).
  3. Eval again.

  With latency removed, the two result files are identical line for line: every summary
  table and all 84 per-source rank rows for the 4 configs. Retrieval now depends only on
  the stored text and the embedding model.
- **Phase 3 answer eval rerun on this index** (Groq gpt-oss-120b; the run spanned the daily
  quota and resumed from the cache):
  - Overall still 43/61, and no question changed between right and wrong.
  - Reference page in the prompt: 60% → 58%. q10 and q24 now get it; q13, q46 and q57 lose
    it, and q13 is still answered correctly from another page.
  - Reference page cited: 39% → 31%. On six lookups that are still correct (q28, q29, q35,
    q38, q40, q46), the model cites a different page printing the same figure, or fewer
    pages. Reports print key figures on several pages (highlights, MD&A, statements), and
    this metric only credits the reference page. q07 and q58 moved the other way.
  - So "cited" is a strict lower bound on correct citation. Answer accuracy and "in prompt"
    are the numbers to compare.
- **These are the current retrieval numbers** for Phases 3 and 4. The LLM reruns use this
  index. `eval/retrieval_results.md` stays the Phase 2 record on the old index.
- **Alternatives:**
  - Raise HNSW's `search_ef`: closer to exact, but still build-dependent.
  - FAISS `IndexFlatIP`: exact, but a new dependency for what numpy does in 30 lines.
  - Drop Chroma entirely: it still earns its place as a persistent store with
    incremental updates.
- **Scale note:** exact search is linear in the corpus. At 6 reports it is faster than HNSW.
  At hundreds of reports an approximate index would come back, with a fixed build seed and
  high `search_ef`, and the eval would have to be rerun after each rebuild.

### 50. Phase 6 backend: FastAPI that streams the agent's steps
- **Chosen:** `api/app.py`, with three endpoints:
  - `GET /api/reports`
  - `POST /api/ask`, which returns NDJSON: one `step` event per agent step as it happens,
    then one `answer` or `error` event.
  - `GET /api/pdf/{company}/{fy}`, which serves the PDF. Citation links add `#page=<pdf_page>`,
    and browsers' built-in viewers open at that page.
- **Why stream:** one question takes 2–4 LLM calls, 5–30 s live. Showing the plan and each
  retrieval as it happens explains the agent better than a spinner, and the steps panel is
  half the point of the UI.
  - The agent hook is one line: `answer(question, on_step=...)`. `result["steps"]` became a
    list that also calls the callback on each append (`StepLog`), so none of the dozen
    places that record steps changed. Without a callback it behaves exactly as before, and
    the eval is unaffected.
- **Alternatives for streaming:**
  - Server-sent events: the browser's `EventSource` only does GET, and the question doesn't
    belong in a URL.
  - WebSocket: two-way, which isn't needed.
  - Polling a job id: needs job state on the server.
  - NDJSON over a normal POST, read with `fetch` plus a stream reader, needs none of these.
- **Choosing reports** reuses the agent's existing `reports` argument. Each request builds a
  cheap `Agent(tools, llm, reports)`, and the models load once.
  - With all six reports selected, the planner prompt is the eval's, so its answers hit the
    LLM cache.
- **One question at a time:** a lock around the agent. The models are shared, and there is one
  free-tier quota; concurrent users aren't a goal.
- **Errors arrive as an event**, not a broken stream. That includes "free quota used up",
  which says so plainly rather than falling over.
- **LLM modes**, set with `ANNUALLENS_LLM`:
  - `live` (default): Groq, falling back to Gemini. CLAUDE.md allows the fallback for
    interactive use.
  - `offline`: cached answers only. Groq-only provider chain, because the cache key includes
    the chain, so this matches the eval's entries. The HTTP transport refuses every call
    and the key is a dummy, so nothing can reach a provider by accident.
  - `fake`: the real agent code with canned passages and canned LLM replies (`api/fake.py`).
    It needs no models and no network, so the frontend can be built while the eval holds
    the quota. Its answer and pages are made up, and the UI shows a banner saying so.
- **PDF serving:** only the six known (company, year) pairs map to a file, so the URL can't
  name any other path. The server is meant to listen on 127.0.0.1.
- **Upload not built.** CLAUDE.md asks for "upload or select". Docling takes 1.5–2 hours per
  report on this CPU, so upload would need a job queue and progress page, plus re-indexing
  while the server runs. Selecting among the indexed reports covers the demo. Upload is the
  first thing to add if the corpus grows.

### 51. Phase 6 frontend: React + Vite + Tailwind, plain JavaScript
- **Chosen:** `frontend/`, a single page:
  - report checkboxes, with a link to each PDF;
  - a question box with the three CLAUDE.md example questions;
  - the answer with inline citation chips, notes and a source list;
  - a live timeline of the agent's steps.
- **Why React over Streamlit:** CLAUDE.md allows Streamlit for a first version, but this is a
  portfolio project for engineering roles. Streamlit also re-runs the whole script on each
  interaction, which fights a streamed, step-by-step view.
- **Vite and Tailwind v4:** no config files beyond `vite.config.js`. In development Vite
  forwards `/api` to uvicorn, so there is no CORS setup.
- **Plain JavaScript, not TypeScript:** about 400 lines in five files. Types would add a build
  step and annotations for little safety at this size. The data shapes are set by the API and
  covered by its tests.
- **Citations are linked by the backend.** `api.answer_parts` turns the answer text into text
  parts and citation parts. The frontend never parses citation strings; it renders the parts.
  A link opens the PDF at `pdf_page`, and the label shows `printed_page`, or "PDF p. N" when
  there is none.
- **Steps are described by the frontend** (`src/steps.js`), mirroring the CLI's `show_step`.
  Steps name passages S1, S2, …; once the answer arrives they show as page labels, using the
  ordered source list the API adds.
- **`?q=<question>`** asks on load. This gives shareable links, and lets a headless browser
  screenshot a finished answer.
- **Stop** stops showing the answer. The server still finishes the question, and its answer
  is cached. Cancelling inside the agent would mean checking a flag between steps, for a
  rare case.
- **Tests:**
  - Vitest for the step descriptions, the Indian-grouped amounts and the NDJSON line
    splitter.
  - pytest for the API.
  - A headless Edge screenshot in fake mode to check the layout.
  - Vitest must run from an upper-case drive path (`D:\…`). From `d:\…` it loads twice and
    finds no tests: a Windows path-case quirk, not a code problem.

### 52. Frontend polish: tested contrast, dark mode, PDF panel, the agent's work
- **Colour tokens with a contrast test.**
  - All colours are CSS variables in `index.css`, one set for light and one for dark, mapped
    to Tailwind names (`text-muted`, `bg-surface`, …). Components never name a raw colour
    for text.
  - `theme.test.js` parses both sets and computes the WCAG contrast ratio of every
    text/background pair the UI uses. It fails below 4.5:1.
  - Why a test rather than a one-off check: a later "slightly lighter grey" can't silently
    break AA. Tailwind's default `stone-400`, used for metadata in the first version, was
    2.5:1 on white and would have failed.
- **Dark mode:**
  - A class on `<html>`, set by an inline script before first paint, so the page doesn't
    flash light.
  - It follows the system setting until the user picks, and the choice is saved in
    localStorage.
- **Companies are told apart by colour:** each company has a text badge (Infosys blue, TCS
  violet, Wipro amber). The same colours are used for report pills and citation chips, so a
  cross-company answer shows at a glance which figure came from which report. There are no
  logos, so no brand assets are used.
- **Layout:** one column (max 64rem). The report picker became toggle pills inside the
  question card, which wrap on a phone where a sidebar wouldn't fit. Buttons are at least
  40 px tall for touch, and the question box grows with its text (CSS `field-sizing`).
- **Copy and share:**
  - "Copy" copies the question, the answer and its sources as plain text.
  - "Share link" copies `?q=…`, plus `&reports=…` when only some reports are selected. The
    link asks the question on open.
- **Examples come from `eval/questions.json` by id** (q27, q56, q13) through `/api/info`, so
  their wording matches the eval's exactly. In offline mode they are answered from the
  cache, because the cache key includes the prompt.
  - Checked on 2026-12-25: q13 is answered offline, from the cache (5.99%, TCS FY25
    p. 179).
  - q27 and q56 aren't cached yet on the exact-search index. The agent eval caches them when
    it reaches them.
- **PDF side panel:**
  - A citation click opens the report in an iframe at `#page=<pdf_page>`. On wide screens it
    sits beside the answer, sticky; below 1024 px it is full screen. It has close (also Esc)
    and open-in-new-tab.
  - Ctrl/Cmd/middle-click still opens a new tab, because citations stay real links.
  - The iframe is keyed on the URL, because some viewers ignore a change to `#page` alone.
  - Phone browsers often won't render a PDF inside a page, and that can't be detected. So on
    narrow screens the panel says so and points to the new-tab link, rather than showing an
    unexplained grey box.
  - Alternative: render pages with pdf.js. That gives full control and works on phones, but
    adds a large dependency and a worker for a portfolio demo. The browser's viewer is free
    and opens at the right page.
- **"How the answer was worked out" card,** built in the browser from the streamed steps by a
  tested pure function (`work.js`):
  - The plan.
  - Each resolved value with company, year, amount, basis and a clickable source page.
    "From the FY25 report (comparative column)" appears when a figure came from the
    following year's report.
  - The restated and standalone-vs-consolidated notes, with their pages as chips.
  - Each calculation with the values substituted in. `pct_change(a, b)` is expanded to
    `(a − b) / b × 100`; a negative input after an operator is bracketed, as in
    `6.06 − (−0.75)`.
  - The raw step timeline stays, collapsed once the answer is in.
  - Why in the browser: the API already streams everything the card needs, and a second
    server-side summary would duplicate it.
- **Stats strip and "How it works":**
  - Pages and chunk counts come from `data/processed`. "Passages indexed" counts the index's
    documents (11,245), which exceeds the chunk count (10,411) because large tables are split
    into row groups.
  - Accuracy comes from `eval/answer_results.json` and `eval/agent_results.json`, re-read when
    a file appears or changes, so the agent's number shows up without a restart. Until then
    the strip says "evaluation in progress".
  - Held-out results are never read by the API.
  - The pipeline diagram is plain HTML: one row per stage, marked LLM or code.
- **Offline cache miss:** a question whose answer isn't cached gets a plain message ("isn't
  cached yet; offline mode makes no LLM requests") instead of a provider error.
  - Found while testing: the dummy key had been the word "offline", which the client's key
    redaction then scrubbed out of the error text.
- **Models load at start-up, not on the first question.**
  - A FastAPI lifespan hook starts a background thread that builds the agent's tools and runs
    one retrieval, which loads the embedder and reranker. That is the eval's warm-up.
  - `GET /api/status` reports `{ready, error, seconds}`. The UI polls it and shows "Loading
    models…", with Ask disabled, until ready.
  - A question that arrives during loading waits for the same load rather than starting a
    second one. A failed load is reported in the status and the UI.
  - In the background, not blocking start-up, so the page and `/api/status` answer during
    the load.
  - Measured in offline mode: models ready 26.7 s after start; the first question (q13,
    cached) then took 4.1 s. Before this change the first question paid the load as well.
  - Fake mode and tests with an injected agent skip the warm-up.
- **Screenshots:** a small Node script drives headless Edge over the DevTools protocol. It
  sets a phone viewport (Edge won't open a window narrower than ~500 px, so window-size
  alone can't do 390 px), the colour scheme, and waits for the answer.

### Environment note
- Python 3.13.6 with torch 2.15.0 (CPU) and docling 2.159.1 installed and imported fine, so
  3.12 was not needed.
