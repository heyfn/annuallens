# Retrieval eval (25 answerable questions, 38 sources)

Filtered: one retrieval per (question, report), filtered to that report, as the agent will do. A source is a hit at k if a chunk from its pdf_page is in the top k; a question is a hit if all its sources are. Latency: per retrieval call, models loaded.

## Filtered by company and fiscal year

| Mode | Source hit@5 | Source hit@10 | Question hit@5 | Question hit@10 | MRR@10 | Median latency |
|---|---|---|---|---|---|---|
| bm25 | 24% | 34% | 24% | 36% | 0.17 | 52 ms |
| vector | 34% | 47% | 44% | 48% | 0.24 | 65 ms |
| hybrid | 39% | 53% | 40% | 56% | 0.28 | 118 ms |
| hybrid_rerank | 45% | 58% | 44% | 60% | 0.35 | 33698 ms |

## Unfiltered (all six reports)

| Mode | Source hit@5 | Source hit@10 | Question hit@5 | Question hit@10 |
|---|---|---|---|---|
| bm25 | 16% | 24% | 16% | 24% |
| vector | 32% | 34% | 40% | 40% |
| hybrid | 29% | 42% | 32% | 48% |
| hybrid_rerank | 34% | 45% | 44% | 52% |

## Filtered source hit@5 by question type

| Type | Sources | bm25 | vector | hybrid | hybrid_rerank |
|---|---|---|---|---|---|
| calculation | 7 | 43% | 14% | 57% | 29% |
| cross_company | 12 | 0% | 0% | 8% | 17% |
| cross_year | 7 | 0% | 29% | 43% | 43% |
| lookup | 12 | 50% | 83% | 58% | 83% |

## Rank of the correct page per source (filtered; - = not in top 10)

| Question | Source (report, PDF p.) | bm25 | vector | hybrid | hybrid_rerank |
|---|---|---|---|---|---|
| q01 lookup | TCS FY25 p.182 | - | 2 | 9 | 2 |
| q02 lookup | TCS FY25 p.230 | 1 | 1 | 1 | 1 |
| q03 lookup | TCS FY25 p.96 | - | - | - | - |
| q04 lookup | TCS FY25 p.86 | 2 | 1 | 2 | 2 |
| q05 lookup | TCS FY25 p.14 | 2 | 1 | 1 | 1 |
| q06 lookup | TCS FY25 p.308 | 1 | 2 | 1 | 1 |
| q07 lookup | TCS FY25 p.14 | 8 | 1 | 1 | 1 |
| q08 lookup | Infosys FY24 p.273 | 1 | 2 | 1 | 1 |
| q09 lookup | Infosys FY25 p.276 | - | 3 | 10 | 2 |
| q10 lookup | Wipro FY25 p.272 | - | 2 | 6 | 1 |
| q11 lookup | Infosys FY25 p.37 | - | - | - | - |
| q12 lookup | Wipro FY25 p.468 | 1 | 1 | 1 | 1 |
| q13 calculation | TCS FY25 p.182 | - | - | - | 6 |
| q14 calculation | TCS FY25 p.230 | - | 8 | 6 | 6 |
| q14 calculation | TCS FY25 p.182 | 3 | 9 | 5 | 10 |
| q15 calculation | Infosys FY25 p.277 | 3 | 2 | 3 | 4 |
| q15 calculation | Infosys FY25 p.276 | - | - | 5 | 6 |
| q16 calculation | Wipro FY25 p.273 | 3 | - | 4 | 1 |
| q16 calculation | Wipro FY25 p.272 | - | - | - | - |
| q17 cross_year | TCS FY25 p.96 | - | - | - | - |
| q18 cross_year | TCS FY25 p.230 | 9 | - | - | - |
| q19 cross_year | Infosys FY24 p.36 | - | 9 | 1 | 1 |
| q19 cross_year | Infosys FY25 p.37 | - | - | 2 | 1 |
| q20 cross_year | Wipro FY24 p.247 | - | 3 | - | 5 |
| q20 cross_year | Wipro FY25 p.272 | - | 4 | - | - |
| q21 cross_company | TCS FY25 p.182 | - | - | - | - |
| q21 cross_company | Infosys FY25 p.276 | - | - | - | - |
| q21 cross_company | Wipro FY25 p.272 | - | 10 | - | 3 |
| q22 cross_company | TCS FY25 p.230 | - | - | 8 | - |
| q22 cross_company | Infosys FY25 p.277 | - | - | - | - |
| q22 cross_company | Wipro FY25 p.273 | - | - | - | - |
| q23 cross_company | TCS FY25 p.96 | - | - | - | - |
| q23 cross_company | Infosys FY25 p.37 | 6 | 10 | 2 | 2 |
| q23 cross_company | Wipro FY25 p.117 | - | - | - | - |
| q24 cross_company | TCS FY25 p.86 | - | - | - | - |
| q24 cross_company | Infosys FY25 p.135 | - | - | - | - |
| q24 cross_company | Wipro FY25 p.468 | - | - | - | - |
| q27 cross_year | Wipro FY25 p.273 | 8 | - | 3 | 10 |
