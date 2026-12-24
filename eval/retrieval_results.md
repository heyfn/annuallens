# Retrieval eval (57 answerable questions, 84 sources)

One retrieval per (question, report), filtered to that report. A source is a hit at k if a chunk from its pdf_page is in the top k; a question is a hit if all its sources are. With 84 sources, one source is 1.2 points: differences under ~5 points are noise. Latency: per filtered retrieval call, models already loaded, on a 2-core i3-1005G1 CPU.

## Agent-style: per-company queries for cross-company questions

| Config | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 | Median latency | p90 latency |
|---|---|---|---|---|---|---|
| bm25 | 36% | 44% | 46% | 0.23 | 59 ms | 71 ms |
| vector | 32% | 48% | 49% | 0.26 | 91 ms | 146 ms |
| vector, all row groups | 32% | 46% | 47% | 0.26 | 90 ms | 114 ms |
| hybrid | 45% | 57% | 60% | 0.35 | 154 ms | 220 ms |
| hybrid, all row groups | 45% | 57% | 60% | 0.35 | 164 ms | 220 ms |
| rerank minilm top15/256 | 48% | 61% | 61% | 0.36 | 1,599 ms | 2,140 ms |

## Raw questions (cross-company questions as written)

| Config | Source hit@5 | Source hit@10 | Question hit@10 | MRR@10 |
|---|---|---|---|---|
| bm25 | 32% | 45% | 46% | 0.23 |
| vector | 33% | 49% | 49% | 0.27 |
| vector, all row groups | 33% | 48% | 47% | 0.26 |
| hybrid | 45% | 58% | 60% | 0.34 |
| hybrid, all row groups | 45% | 58% | 60% | 0.34 |
| rerank minilm top15/256 | 46% | 57% | 60% | 0.35 |

## Cross-company questions only (8 questions, 27 sources)

| Config | Raw hit@5 | Raw hit@10 | Per-company hit@5 | Per-company hit@10 |
|---|---|---|---|---|
| bm25 | 7% | 26% | 19% | 22% |
| vector | 19% | 26% | 15% | 22% |
| vector, all row groups | 19% | 26% | 15% | 22% |
| hybrid | 22% | 33% | 22% | 30% |
| hybrid, all row groups | 22% | 33% | 22% | 30% |
| rerank minilm top15/256 | 26% | 30% | 30% | 41% |

## Unfiltered (all six reports, raw questions)

| Config | Source hit@5 | Source hit@10 | Question hit@10 |
|---|---|---|---|
| bm25 | 21% | 31% | 35% |
| vector | 29% | 38% | 40% |
| vector, all row groups | 29% | 38% | 40% |
| hybrid | 33% | 40% | 46% |
| hybrid, all row groups | 33% | 40% | 46% |
| rerank minilm top15/256 | 36% | 40% | 44% |

## Agent-style source hit@5 by question type

| Type | Sources | bm25 | vector | vector, all row groups | hybrid | hybrid, all row groups | rerank minilm top15/256 |
|---|---|---|---|---|---|---|---|
| calculation | 14 | 36% | 29% | 29% | 50% | 50% | 50% |
| cross_company | 27 | 19% | 15% | 15% | 22% | 22% | 30% |
| cross_year | 11 | 36% | 18% | 18% | 55% | 55% | 55% |
| lookup | 32 | 50% | 53% | 53% | 59% | 59% | 59% |

## Rank of the correct page per source (agent-style; - = not in top 10)

| Question | Source (report, PDF p.) | bm25 | vector | vector, all row groups | hybrid | hybrid, all row groups | rerank minilm top15/256 |
|---|---|---|---|---|---|---|---|
| q01 lookup | TCS FY25 p.182 | - | 2 | 2 | - | - | 3 |
| q02 lookup | TCS FY25 p.230 | 1 | 1 | 1 | 1 | 1 | 1 |
| q03 lookup | TCS FY25 p.96 | 1 | - | - | 7 | 7 | - |
| q04 lookup | TCS FY25 p.86 | 2 | 1 | 1 | 2 | 2 | 2 |
| q05 lookup | TCS FY25 p.14 | 2 | 1 | 1 | 1 | 1 | 1 |
| q06 lookup | TCS FY25 p.308 | 1 | 1 | 1 | 1 | 1 | 1 |
| q07 lookup | TCS FY25 p.14 | 8 | 1 | 1 | 2 | 2 | 1 |
| q08 lookup | Infosys FY24 p.273 | 1 | 2 | 2 | 1 | 1 | 1 |
| q09 lookup | Infosys FY25 p.276 | - | - | - | - | - | - |
| q10 lookup | Wipro FY25 p.272 | - | 10 | - | - | - | - |
| q11 lookup | Infosys FY25 p.37 | - | - | - | - | - | - |
| q12 lookup | Wipro FY25 p.468 | 1 | 2 | 2 | 1 | 1 | 5 |
| q13 calculation | TCS FY25 p.182 | - | - | - | 4 | 4 | 6 |
| q14 calculation | TCS FY25 p.230 | - | 9 | 9 | 7 | 8 | 5 |
| q14 calculation | TCS FY25 p.182 | 4 | 6 | 6 | 5 | 5 | 10 |
| q15 calculation | Infosys FY25 p.277 | 3 | 2 | 2 | 2 | 2 | 2 |
| q15 calculation | Infosys FY25 p.276 | - | - | - | 7 | 7 | 6 |
| q16 calculation | Wipro FY25 p.273 | 3 | 8 | 8 | 2 | 2 | 4 |
| q16 calculation | Wipro FY25 p.272 | - | - | - | - | - | - |
| q17 cross_year | TCS FY25 p.96 | - | - | - | - | - | - |
| q18 cross_year | TCS FY25 p.230 | 10 | - | - | - | - | - |
| q19 cross_year | Infosys FY24 p.36 | - | 9 | 9 | 1 | 1 | 1 |
| q19 cross_year | Infosys FY25 p.37 | - | 10 | 10 | 2 | 2 | 1 |
| q20 cross_year | Wipro FY24 p.247 | - | - | - | - | - | - |
| q20 cross_year | Wipro FY25 p.272 | - | - | - | - | - | - |
| q21 cross_company | TCS FY25 p.182 | - | - | - | - | - | - |
| q21 cross_company | Infosys FY25 p.276 | - | - | - | - | - | - |
| q21 cross_company | Wipro FY25 p.272 | - | - | - | 3 | 3 | 2 |
| q22 cross_company | TCS FY25 p.230 | - | - | - | - | - | - |
| q22 cross_company | Infosys FY25 p.277 | - | - | - | - | - | - |
| q22 cross_company | Wipro FY25 p.273 | 10 | - | - | - | - | - |
| q23 cross_company | TCS FY25 p.96 | - | - | - | - | - | - |
| q23 cross_company | Infosys FY25 p.37 | - | - | - | - | - | - |
| q23 cross_company | Wipro FY25 p.117 | - | - | - | - | - | - |
| q24 cross_company | TCS FY25 p.86 | - | - | - | - | - | - |
| q24 cross_company | Infosys FY25 p.135 | - | - | - | - | - | - |
| q24 cross_company | Wipro FY25 p.468 | - | 7 | 7 | - | - | 9 |
| q27 cross_year | Wipro FY25 p.273 | - | 7 | 7 | 6 | 6 | 8 |
| q28 lookup | Infosys FY25 p.15 | 2 | 1 | 1 | 2 | 2 | 1 |
| q29 lookup | Infosys FY25 p.17 | 9 | - | - | 5 | 5 | 1 |
| q30 lookup | Infosys FY25 p.17 | - | - | - | - | - | - |
| q31 lookup | Infosys FY25 p.15 | 1 | 1 | 1 | 1 | 1 | 1 |
| q32 lookup | Infosys FY25 p.277 | - | - | - | - | - | - |
| q33 lookup | Infosys FY24 p.272 | - | 8 | 8 | - | - | - |
| q34 lookup | Infosys FY25 p.11 | - | - | - | - | - | - |
| q35 lookup | Infosys FY25 p.135 | - | - | - | 4 | 4 | 1 |
| q36 lookup | TCS FY25 p.14 | 10 | 6 | 6 | 6 | 6 | 7 |
| q37 lookup | TCS FY25 p.23 | 1 | 1 | 1 | 1 | 1 | 1 |
| q38 lookup | TCS FY25 p.14 | 3 | 1 | 1 | 2 | 2 | 3 |
| q39 lookup | TCS FY24 p.9 | 1 | 4 | 4 | 1 | 1 | 1 |
| q40 lookup | TCS FY24 p.11 | 8 | - | - | 6 | 6 | 6 |
| q41 lookup | Wipro FY25 p.16 | 1 | 4 | 4 | 2 | 2 | 1 |
| q42 lookup | Wipro FY25 p.19 | - | - | - | - | - | - |
| q43 lookup | Wipro FY25 p.18 | 1 | 1 | 1 | 1 | 1 | 1 |
| q44 lookup | Wipro FY25 p.153 | 5 | 1 | 1 | 3 | 3 | 1 |
| q45 lookup | Wipro FY24 p.105 | - | - | - | 1 | 1 | 1 |
| q46 lookup | Infosys FY25 p.17 | 3 | 2 | 2 | 1 | 1 | 6 |
| q47 lookup | Wipro FY25 p.22 | - | 8 | 8 | - | - | - |
| q48 calculation | Infosys FY25 p.276 | - | - | - | 8 | 8 | 8 |
| q49 calculation | Infosys FY25 p.277 | 2 | - | - | 1 | 1 | 2 |
| q50 calculation | Wipro FY25 p.273 | 2 | - | - | 7 | 7 | 2 |
| q51 calculation | TCS FY25 p.182 | - | 3 | 3 | 4 | 4 | 3 |
| q51 calculation | TCS FY25 p.96 | - | 5 | 5 | - | - | - |
| q52 calculation | Infosys FY25 p.15 | 6 | 1 | 1 | 1 | 1 | 3 |
| q52 calculation | Infosys FY25 p.276 | - | - | - | - | - | - |
| q53 cross_year | TCS FY24 p.9 | 3 | 6 | 6 | 1 | 1 | 1 |
| q53 cross_year | TCS FY25 p.86 | 2 | 1 | 1 | 1 | 1 | 2 |
| q54 cross_year | Infosys FY25 p.135 | 1 | 1 | 1 | 1 | 1 | 1 |
| q55 cross_year | Wipro FY25 p.117 | 1 | - | - | 2 | 2 | 4 |
| q56 cross_company | Infosys FY25 p.276 | - | - | - | - | - | - |
| q56 cross_company | TCS FY25 p.182 | - | - | - | - | - | - |
| q56 cross_company | Wipro FY25 p.272 | - | - | - | - | - | - |
| q57 cross_company | Infosys FY25 p.276 | - | - | - | - | - | 4 |
| q57 cross_company | Infosys FY25 p.37 | - | - | - | - | - | - |
| q57 cross_company | TCS FY25 p.182 | - | - | - | 8 | 8 | 5 |
| q57 cross_company | TCS FY25 p.96 | 5 | 3 | 3 | 1 | 1 | 7 |
| q57 cross_company | Wipro FY25 p.272 | - | - | - | - | - | - |
| q57 cross_company | Wipro FY25 p.117 | - | - | - | - | - | - |
| q58 cross_company | Wipro FY25 p.273 | - | 10 | 10 | 1 | 1 | 2 |
| q58 cross_company | TCS FY25 p.230 | 2 | - | - | - | - | 7 |
| q58 cross_company | Infosys FY25 p.277 | 5 | - | - | 2 | 2 | 3 |
| q59 cross_company | TCS FY25 p.23 | 2 | 1 | 1 | 1 | 1 | 1 |
| q59 cross_company | Infosys FY25 p.17 | - | 4 | 4 | 7 | 7 | 1 |
| q59 cross_company | Wipro FY25 p.16 | 5 | 1 | 1 | 1 | 1 | 1 |

## Reranker options: earlier run (27-question set, 25 answerable, 38 sources)

Measured before one-per-table and before q28-q61 were added, so not comparable row for row
with the tables above; kept for the latency. Agent-style, filtered.

| Config | Source hit@5 | Source hit@10 | MRR@10 | Median latency | p90 latency |
|---|---|---|---|---|---|
| hybrid (no reranker) | 37% | 47% | 0.26 | 145 ms | 196 ms |
| rerank bge top30/512 | 39% | 50% | 0.28 | 35.7 s | 51.9 s |
| rerank bge top15/512 | 39% | 47% | 0.27 | 14.3 s | 19.0 s |
| rerank bge top15/256 | 34% | 45% | 0.26 | 7.4 s | 14.4 s |
| rerank minilm top30/256 | 39% | 47% | 0.26 | 2.9 s | 3.4 s |
| rerank minilm top15/256 | 37% | 50% | 0.27 | 1.4 s | 1.5 s |
