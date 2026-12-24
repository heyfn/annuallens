# Answer eval (61 questions)

Phase 3 answerer: one filtered lookup per report the question names, hybrid + MiniLM reranker, 12 passages at most, one LLM call, arithmetic by the LLM. LLM: groq openai/gpt-oss-120b, temperature 0, one provider for the whole run. Numeric answers correct within 1%; text answers graded by Groq qwen3.8-27b with a fixed rubric; not-found questions correct only when refused. With 61 questions one question is 1.6 points.

| Metric | Result |
|---|---|
| **Overall accuracy** | **43/61 (70%)** |
| Numeric answers within 1% | 32/43 |
| Text answers (LLM-graded) | 7/14 |
| Not-found questions refused | 4/4 |
| False refusals (answerable questions refused) | 13/57 |
| Source page cited in the answer | 39% of sources |
| Source page in the prompt (retrieval) | 60% of sources |
| Answers with no citation | 0 |
| Markers naming no source (dropped) | 0 |
| Median latency (retrieval + LLM) | 3.8 s |
| Median retrieval / LLM time | 1.4 s / 0.7 s |
| LLM requests per question (mean) | 1.0 |

## By question type

| Type | Questions | Correct | Source cited | Source in prompt |
|---|---|---|---|---|
| lookup | 32 | 26/32 (81%) | 53% | 69% |
| calculation | 9 | 7/9 (78%) | 28% | 67% |
| cross_year | 8 | 3/8 (38%) | 31% | 50% |
| cross_company | 8 | 3/8 (38%) | 4% | 27% |
| not_found | 4 | 4/4 (100%) | - | - |

## Per question

| Question | Correct | Expected | Got | Why | Cited |
|---|---|---|---|---|---|
| q01 lookup | yes | 255324 INR crore | 255324 INR crore | got 255324 vs 255324 | TCS FY25, p. 179 |
| q02 lookup | yes | 134.19 INR | 134.19 INR | got 134.19 vs 134.19 | TCS FY25, p. 227 |
| q03 lookup | no | 607979 employees | Not found | false refusal: model found no answer in the sources | - |
| q04 lookup | yes | 13.3 % | 13.3 % | got 13.3 vs 13.3 | TCS FY25, p. 11 |
| q05 lookup | yes | 39.4 USD billion | 39.4 USD billion | got 39.4 vs 39.4 | TCS FY25, p. 11 |
| q06 lookup | yes | 65.1 % | 65.1 % | got 65.1 vs 65.1 | TCS FY25, p. 305 |
| q07 lookup | yes | K Krithivasan | (text) | grader: The candidate correctly identifies K Krithivasan as the signatory, matching the reference answer. | TCS FY25, p. 69 |
| q08 lookup | yes | 26233 INR crore | 26233 INR crore | got 26233 vs 26233 | Infosys FY24, p. 300 |
| q09 lookup | yes | 162990 INR crore | 162990 INR crore | got 162990 vs 162990 | Infosys FY25, p. 349 |
| q10 lookup | no | 890884 INR million | Not found | false refusal: model found no answer in the sources | - |
| q11 lookup | no | 323578 employees | Not found | false refusal: model found no answer in the sources | - |
| q12 lookup | no | 14.81 % | Not found | false refusal: model found no answer in the sources | - |
| q13 calculation | yes | 5.99 % | 6 % | got 6 vs 5.99 | TCS FY25, p. 68; TCS FY25, p. 86 |
| q14 calculation | yes | 19.02 % | 19 % | got 19 vs 19.02 | TCS FY25, p. 68; TCS FY25, p. 86 |
| q15 calculation | yes | 16.39 % | 16.39 % | got 16.39 vs 16.39 | Infosys FY25, p. 305; Infosys FY25, p. 304 |
| q16 calculation | no | 14.74 % | Not found | false refusal: model found no answer in the sources | - |
| q17 cross_year | no | 6433 employees | Not found | false refusal: model found no answer in the sources | - |
| q18 cross_year | no | 6.6 % | Not found | false refusal: model found no answer in the sources | - |
| q19 cross_year | yes | 6338 employees | 6338 employees | got 6338 vs 6338 | Infosys FY24, p. 63; Infosys FY25, p. 65 |
| q20 cross_year | no | -0.75 % | -0.78 % | got -0.78 vs -0.75 | Wipro FY25, p. 38 |
| q21 cross_company | yes | TCS, INR 2,55,324 crore | 255324 INR crore | grader: The candidate correctly identifies TCS as the company with the highest revenue and provides the exact figure of  | TCS FY25, p. 68 |
| q22 cross_company | yes | TCS (19.02%) > Infosys (16.39%) > Wipro (14.74%) ranking | (text) | grader: The candidate correctly identifies the ranking order (TCS > Infosys > Wipro) and provides figures (19.0%, 16.4%, | Infosys FY25, pp. 28-29; TCS FY25, p. 68; Wipro FY25, p. 114 |
| q23 cross_company | no | TCS (607,979) > Infosys (323,578) > Wipro (233,346) | 323578 employees | grader: The candidate incorrectly identifies Infosys as having the largest headcount, whereas the reference states TCS h | Infosys FY25, p. 106 |
| q24 cross_company | no | TCS lowest at 13.3%; Infosys 14.1%; Wipro 14.81% | Not found | false refusal: model found no answer in the sources | - |
| q25 not_found | yes | Not found in the reports | Not found | refused | - |
| q26 not_found | yes | Not found in the reports | Not found | refused | - |
| q27 cross_year | no | 20.31 % | -39.9 % | got -39.9 vs 20.31 | Wipro FY24, p. 322; Wipro FY25, p. 38 |
| q28 lookup | yes | 34549 INR crore | 34549 INR crore | got 34549 vs 34549 | Infosys FY25, pp. 28-29 |
| q29 lookup | yes | 21.1 % | 21.1 % | got 21.1 vs 21.1 | Infosys FY25, p. 104; Infosys FY25, pp. 32-33 |
| q30 lookup | yes | 43 INR | 43 ₹ per share | got 43 vs 43 | Infosys FY25, p. 63 |
| q31 lookup | yes | 11.6 USD billion | 11.6 US$ billion | got 11.6 vs 11.6 | Infosys FY25, pp. 28-29 |
| q32 lookup | yes | 64.5 INR | 64.5 INR | got 64.5 vs 64.5 | Infosys FY25, pp. 28-29 |
| q33 lookup | yes | 153670 INR crore | 153670 INR crore | got 153670 vs 153670 | Infosys FY24, p. 343 |
| q34 lookup | yes | Salil Parekh | (text) | grader: The candidate correctly identifies Salil Parekh as the CEO and MD, matching the reference answer. | Infosys FY25, pp. 22-23 |
| q35 lookup | yes | 22.2 % | 22.2 % | got 22.2 vs 22.2 | Infosys FY25, p. 163 |
| q36 lookup | yes | 126 INR | 126 ₹ per share | got 126 vs 126 | TCS FY25, p. 12 |
| q37 lookup | yes | 24.3 % | 24.3 % | got 24.3 vs 24.3 | TCS FY25, p. 20 |
| q38 lookup | yes | 94 % | 94 % | got 94 vs 94 | TCS FY25, p. 11 |
| q39 lookup | yes | 12.5 % | 12.5 % | got 12.5 vs 12.5 | TCS FY24, p. 9; TCS FY24, p. 74 |
| q40 lookup | yes | 73 INR | 73 ₹ per share | got 73 vs 73 | TCS FY24, p. 55; TCS FY24, p. 8; TCS FY24, p. 11 |
| q41 lookup | yes | 17.1 % | 17.1 % | got 17.1 vs 17.1 | Wipro FY25, p. 27 |
| q42 lookup | no | Srinivas Pallia | Not found | false refusal: model found no answer in the sources | - |
| q43 lookup | yes | 63 large deals worth USD 5.4 billion | 63 deals | grader: The candidate correctly states the number of large deals (63) and their total value ($5.4 billion), matching the | Wipro FY25, p. 30 |
| q44 lookup | yes | 6 INR | 6 H per equity share | got 6 vs 6 | Wipro FY25, p. 167; Wipro FY25, p. 61; Wipro FY25, p. 452 |
| q45 lookup | yes | 234054 employees | 234054 employees | got 234054 vs 234054 | Wipro FY24, p. 115 |
| q46 lookup | yes | Infosys Topaz | (text) | grader: The candidate correctly identifies 'Infosys Topaz' as the AI offering, matching the reference answer. | Infosys FY25, p. 99; Infosys FY25, pp. 32-33 |
| q47 lookup | no | ai360 | (text) | grader: The candidate states the strategy is an 'AI-first' approach, whereas the reference answer identifies the specifi | Wipro FY25, p. 3 |
| q48 calculation | yes | 6.06 % | 6.1 % | got 6.1 vs 6.06 | Infosys FY25, p. 349 |
| q49 calculation | yes | 1.83 % | 1.83 % | got 1.83 vs 1.83 | Infosys FY24, p. 365; Infosys FY25, p. 305 |
| q50 calculation | yes | 18.92 % | 18.92 % | got 18.92 vs 18.92 | Wipro FY25, p. 40 |
| q51 calculation | no | 42.0 INR lakh | Not found | false refusal: model found no answer in the sources | - |
| q52 calculation | yes | 129.2 % | 129.2 % | got 129.2 vs 129.2 | Infosys FY25, pp. 28-29 |
| q53 cross_year | yes | 0.8 percentage points | 0.8 percentage points | got 0.8 vs 0.8 | TCS FY24, p. 9; TCS FY25, p. 11 |
| q54 cross_year | no | 1.5 percentage points | Not found | false refusal: model found no answer in the sources | - |
| q55 cross_year | yes | -708 employees | -708 employees | got -708 vs -708 | Wipro FY25, p. 131 |
| q56 cross_company | no | Infosys (6.06%) > TCS (5.99%) > Wipro (-0.75%) | 6.1 % | grader: The candidate incorrectly states Wipro's revenue growth as a 2.3% decline, whereas the reference answer indicate | Infosys FY25, pp. 28-29; TCS FY25, p. 68; Wipro FY25, p. 30 |
| q57 cross_company | no | Infosys (INR 50.4 lakh) > TCS (INR 42.0 lakh) > Wipro (INR 38.2 lakh) | Not found | false refusal: model found no answer in the sources | - |
| q58 cross_company | no | Wipro (18.92%) > TCS (5.76%) > Infosys (1.83%) | Not found | false refusal: model found no answer in the sources | - |
| q59 cross_company | yes | TCS (24.3%); Infosys 21.1%; Wipro IT services 17.1% | 24.3 % | grader: The candidate correctly identifies TCS as the company with the highest operating margin and provides the accurat | TCS FY25, p. 20 |
| q60 not_found | yes | Not found in the reports | Not found | refused | - |
| q61 not_found | yes | Not found in the reports | Not found | refused | - |
