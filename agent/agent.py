"""Phase 4 agent: plan -> retrieve -> extract (-> one retry) -> resolve -> calculate -> compose.

A fixed pipeline, not a tool-calling loop: the LLM decides what to look up and what to
compute, and code runs the lookups, picks between candidate values, and does all
arithmetic. That costs 2 LLM requests for a plain lookup and 3 when there is a calculation
or a note to explain (+1 only when a value is missing), against 4-8 for a loop that calls
the model after every tool call (DECISIONS 46).

    agent = Agent()
    result = agent.answer("By what percentage did Wipro's consolidated basic EPS change from FY24 to FY25?")
    result["answer"], result["value"], result["citations"], result["steps"]

The result has the same keys as the Phase 3 Answerer's, plus "steps" and "llm_calls", so
the eval scores both the same way.
"""
import ast
import json
import re
import time

from agent.calculator import FUNCTIONS, CalculationError, calculate
from agent.resolve import resolve, verify_sources
from agent.tools import Tools
from answer.citations import page_label, resolve as resolve_markers
from answer.generate import NOT_FOUND
from answer.query import available_reports, report_year
from llm.client import LLM

MAX_SOURCES = 18       # passages in the extract prompt (~4.5k tokens; Groq allows 8k a minute)
MAX_PER_LOOKUP = 5
MIN_PER_LOOKUP = 2
RETRY_TOP_K = 3

PLAN_PROMPT = """You plan how to answer a question about company annual reports. You do not answer it.

Available reports: {reports}. Fiscal years run April-March: FY25 = year ended March 31, 2025.

Return JSON:
{{"answerable": true or false,
 "variables": [{{"name": "<snake_case>", "company": "<one of the companies above>", "period": "<FYxx the figure is for>",
                 "metric": "<what to read, precisely>", "basis": "consolidated" or "standalone" or null,
                 "query": "<search query for this one figure>"}}],
 "calculations": [{{"name": "<snake_case>", "expression": "<arithmetic over variable names>", "unit": "<unit of the result>"}}],
 "final": "<name of the variable or calculation that is the headline number of the answer, or null>"}}

Rules:
- "answerable": false if the question is about a company not listed, or a period the reports cannot cover (after FY25, or a quarter). Then return empty lists.
- One variable per company, period and metric. A comparison of companies or years needs a variable for each company and each year.
- basis: "consolidated" for financial-statement figures unless the question says standalone; null for things with no basis (names, headcount, attrition, deal values).
- query: name the company, the year and the exact line item; for headline financial figures also name the statement, e.g. "Wipro revenue from operations FY25 consolidated statement of profit and loss". For KPIs use the report's wording, e.g. "TCS headcount including subsidiaries March 31 2025".
- Expressions may use only variable names, numbers, + - * / ** ( ) and abs, round, min, max, pct_change(new, old) (returns a percentage). Write "* 100" for a ratio expressed in %. Units of amounts are converted automatically: set "unit" to the wanted result unit, e.g. "INR lakh", "%", "employees", "percentage points".
- No calculation when the answer is read directly (a figure, a name).
- Every figure that must be read from a report is a variable; calculations only combine variables.

Example: "How much did Acme's consolidated net profit grow from FY24 to FY25?" ->
{{"answerable": true,
 "variables": [{{"name": "acme_profit_fy25", "company": "Acme", "period": "FY25", "metric": "consolidated net profit (profit for the year)", "basis": "consolidated", "query": "Acme profit for the year FY25 consolidated statement of profit and loss"}},
               {{"name": "acme_profit_fy24", "company": "Acme", "period": "FY24", "metric": "consolidated net profit (profit for the year)", "basis": "consolidated", "query": "Acme profit for the year FY24 consolidated statement of profit and loss"}}],
 "calculations": [{{"name": "acme_profit_growth", "expression": "pct_change(acme_profit_fy25, acme_profit_fy24)", "unit": "%"}}],
 "final": "acme_profit_growth"}}"""

EXTRACT_PROMPT = """You read numbered passages from annual reports and report the values asked for. You do not compute anything.

For each variable, report EVERY passage that states its value, as a separate candidate: the same figure may appear in two reports (the later report repeats it as the comparative column) or on two bases (consolidated and standalone). Each variable says which reports to look in: when it names a later report's "comparative column", read the previous-year column of that report's tables and report that value too, even if it differs from the earlier report (figures are sometimes restated). Read the right column: tables show the previous year beside the current one.

Each candidate: {{"name": "<variable name>", "value": <number as printed, without commas; text for names>, "unit": "<from the table's units line or the text, e.g. INR crore, INR million, %, employees>", "basis": "consolidated" | "standalone" | "segment" | "other", "source": <passage number>}}
- basis "consolidated" or "standalone" from the statement, part or section the passage belongs to. "segment" for segment results, management-discussion tables built on segment reporting, or constant-currency figures. "other" when nothing is stated.
- Prefer figures from the audited financial statements. If a table footnote says the reported (statement) figure differs from the table, report the footnote figure as "consolidated" and the table figure as "segment".
- The rupee sign often appears as another character (` or C, H, I, K) in these PDFs. Per-share amounts (EPS, dividend per share) are in INR, not the table's million/crore unit.

If a variable is not in the passages, add it to "missing" with either a better search query or the table_id of a passage whose full table would contain it (e.g. a long table shown in part).
{answer_rule}
Return JSON: {{"candidates": [...], "missing": [{{"name": "...", "query": "<or null>", "table_id": "<or null>"}}]{answer_field}}}"""

EXTRACT_ANSWER_RULE = """
Also write "answer": the answer to the question in 1-3 sentences, citing each figure with its passage marker like [S3]; or set "not_found": true if the passages do not contain it."""
EXTRACT_ANSWER_FIELD = ', "answer": "...", "not_found": false'

COMPOSE_PROMPT = """You write the final answer to a question about company annual reports from values that have already been read and calculated. Do NO arithmetic yourself: use the calculated results exactly (round percentages to 2 decimals, amounts as printed).

Rules:
- Cite every figure with its source marker as given, e.g. [S3]; a calculated result cites the markers of its inputs.
- If a value has notes, say so in the answer: a restated figure ("FY24 EPS as restated in the FY25 report"), the basis used ("consolidated; standalone was X"), or a segment-only figure.
- For a comparison or ranking, give every company's (or year's) figure, in the order of the "ranking" line when there is one, even if the question asks only for the top one.
- If the values do not answer the question (needed values missing), set "not_found": true.

Return JSON: {"answer": "<1-4 sentences with [S#] markers>", "not_found": false}"""


def number(value):
    """'2,55,324' -> 255324.0; '(2,628)' -> -2628.0; text that is not a number is kept."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip()
        negative = text.startswith("(") and text.endswith(")")
        cleaned = re.sub(r"[,\s%()]", "", text)
        try:
            return -float(cleaned) if negative else float(cleaned)
        except ValueError:
            return value
    return value


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise ValueError(f"reply is not JSON: {text[:200]!r}") from None
        return json.loads(match.group(0))


def format_source(n: int, hit: dict) -> str:
    m = hit["metadata"]
    table = f" | table_id: {m['table_id']}" if m.get("table_id") else ""
    return (f"[S{n}] {m['company']} {m['fiscal_year']} annual report, "
            f"{page_label(m['printed_page'], m['pdf_page'])}{table}\n{hit['text']}")


def plan_problems(plan: dict) -> list[str]:
    """What is wrong with a plan, checked in code: every expression must parse and use only
    variables or earlier calculations; every variable needs a company and a period."""
    problems = []
    if plan.get("answerable") is False:
        return problems
    variables = [v for v in plan.get("variables") or [] if isinstance(v, dict)]
    known = set()
    for v in variables:
        if not v.get("name") or not v.get("company") or not v.get("period"):
            problems.append(f"variable {v.get('name')!r} needs a name, company and period")
        known.add(v.get("name"))
    for c in plan.get("calculations") or []:
        if not isinstance(c, dict):
            continue
        try:
            tree = ast.parse(str(c.get("expression", "")), mode="eval")
        except SyntaxError:
            problems.append(f"calculation {c.get('name')!r} has an expression that does not parse: "
                            f"{c.get('expression')!r} (a figure to read must be a variable, not a calculation)")
            continue
        unknown = sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - known - set(FUNCTIONS))
        if unknown:
            problems.append(f"calculation {c.get('name')!r} uses {', '.join(unknown)}, which are not variables")
        known.add(c.get("name"))
    return problems


def rank_results(results: dict) -> str:
    """'tcs_growth 5.99 % > wipro_growth -0.75 %' when 2+ results share a unit, else ''."""
    units = {out["unit"] for out in results.values()}
    if len(results) < 2 or len(units) != 1:
        return ""
    ordered = sorted(results.items(), key=lambda item: item[1]["value"], reverse=True)
    return " > ".join(f"{name} {out['value']:.4g} {out['unit'] or ''}".strip() for name, out in ordered)


def _amount(v: dict) -> str:
    value = v["value"]
    if not isinstance(value, (int, float)):
        return str(value)
    value = int(value) if float(value).is_integer() else value
    return f"{value:,} {v.get('unit') or ''}".strip()


def add_notes(answer: str, variables: list[dict], resolved: dict) -> str:
    """Append, in code, what the resolution rules decided, unless the answer already says it:
    a restated figure, the basis used when the other was also reported, or a basis fallback.
    Written from the stored values and markers, so it can't be dropped or misquoted."""
    sentences = []
    for var in variables:
        r = resolved.get(var["name"])
        if not r:
            continue
        what = f"{var.get('company')}'s {var.get('period')} {var.get('metric')}"
        old = r.get("restated_from")
        if old and "restat" not in answer.lower():
            sentences.append(f"{what} is the restated figure from the {r['report']} report, "
                             f"{_amount(r)} [S{r['source']}]; the {old['report']} report showed "
                             f"{_amount(old)} [S{old['source']}].")
        other = r.get("other_basis")
        if other and other["basis"].lower() not in answer.lower():
            sentences.append(f"{what} is the {r.get('basis')} figure; the {other['basis']} figure is "
                             f"{_amount(other)} [S{other['source']}].")
        instead = r.get("basis_used_instead")
        if instead and instead.lower() not in answer.lower():
            sentences.append(f"For {what}, only a {instead} figure was found, not a "
                             f"{var.get('basis') or 'consolidated'} one.")
    return " ".join([answer.strip(), *("Note: " + s for s in sentences)]).strip()


class StepLog(list):
    """result["steps"], which also hands each step to a callback as it is appended, so a caller
    (the API) can show steps live while the agent is still working."""

    def __init__(self, on_step=None):
        super().__init__()
        self.on_step = on_step

    def append(self, step: dict) -> None:
        super().append(step)
        if self.on_step:
            self.on_step(step)


class Agent:
    def __init__(self, tools: Tools | None = None, llm: LLM | None = None, reports: set | None = None):
        self.tools = tools or Tools()
        self.llm = llm or LLM()
        self.reports = reports if reports is not None else available_reports()

    # ---------- LLM ----------
    def _ask(self, system: str, user: str, result: dict, step: str, max_tokens: int = 2048) -> dict:
        reply = self.llm.complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                  json_mode=True, max_tokens=max_tokens)
        result["llm_calls"] += 1
        result["llm_s"] += reply.seconds
        result["provider"], result["model"] = reply.provider, reply.model
        result["cached"] = reply.cached if result["cached"] is None else (result["cached"] and reply.cached)
        try:
            return parse_json(reply.text)
        except (ValueError, json.JSONDecodeError) as error:
            result["steps"].append({"step": step, "error": str(error)})
            raise

    # ---------- retrieval ----------
    def _reports_for(self, var: dict) -> list[str]:
        """The variable's own report and the next one (comparative column), where they exist."""
        years = {fy for c, fy in self.reports if c == var.get("company")}
        period = str(var.get("period") or "")
        if not re.fullmatch(r"FY\d{2}", period):
            return sorted(years)[-1:]
        own = period if period in years else None
        following = report_year(f"FY{int(period[2:]) + 1:02d}", years) if own else report_year(period, years)
        return [fy for fy in dict.fromkeys([own, following]) if fy]

    def _gather(self, lookups: list[tuple[str, str, str]], top_k: int, sources: list[dict],
                result: dict, cap: int = MAX_SOURCES) -> list[dict]:
        """Run (query, company, year) lookups; add new passages to `sources`, interleaved by rank."""
        started = time.perf_counter()
        ranked = []
        for query, company, fy in lookups:
            hits = self.tools.retrieve(query, company, fy, top_k=top_k)
            ranked.append(hits)
            result["steps"].append({"step": "retrieve", "query": query, "company": company, "fiscal_year": fy,
                                    "pages": [h["metadata"]["pdf_page"] for h in hits]})
        seen, added = {s["id"] for s in sources}, []
        for rank in range(top_k):
            for hits in ranked:
                if rank < len(hits) and hits[rank]["id"] not in seen and len(sources) < cap:
                    seen.add(hits[rank]["id"])
                    sources.append(hits[rank])
                    added.append(hits[rank])
        result["retrieval_s"] += time.perf_counter() - started
        return added

    # ---------- main ----------
    def answer(self, question: str, on_step=None) -> dict:
        """on_step(step) is called with each step as it happens (optional)."""
        result = {"question": question, "steps": StepLog(on_step), "sources": [], "llm_calls": 0, "llm_s": 0.0,
                  "retrieval_s": 0.0, "provider": None, "model": None, "cached": None}
        try:
            return self._answer(question, result)
        except (ValueError, json.JSONDecodeError) as error:
            return self._finish(result, [], None, None, NOT_FOUND, not_found=True,
                                reason=f"agent error: {error}")

    def _answer(self, question: str, result: dict) -> dict:
        companies = sorted({c for c, _ in self.reports})
        years = sorted({fy for _, fy in self.reports})
        reports_text = f"{', '.join(companies)}, each for {', '.join(years)}"

        # 1. plan, re-planned once if the plan is broken
        system = PLAN_PROMPT.format(reports=reports_text)
        plan = self._ask(system, f"Question: {question}", result, "plan", 1500)
        problems = plan_problems(plan)
        if problems:
            result["steps"].append({"step": "plan", "error": "; ".join(problems)})
            plan = self._ask(system, f"Question: {question}\n\nYour previous plan was invalid: "
                                     f"{'; '.join(problems)}.\nPrevious plan: {json.dumps(plan)}\n"
                                     "Return the full corrected plan.", result, "replan", 1500)
        variables = [v for v in plan.get("variables") or [] if isinstance(v, dict) and v.get("name")]
        calculations = [c for c in plan.get("calculations") or [] if isinstance(c, dict) and c.get("expression")]
        result["steps"].append({"step": "plan", "answerable": plan.get("answerable", True),
                                "variables": variables, "calculations": calculations, "final": plan.get("final")})
        if plan.get("answerable") is False or not variables:
            return self._finish(result, [], None, None, NOT_FOUND, not_found=True,
                                reason="planner: not covered by the reports")

        # 2. retrieve: one lookup per variable and report
        lookups = list(dict.fromkeys((v.get("query") or v["metric"], v["company"], fy)
                                     for v in variables for fy in self._reports_for(v)))
        if not lookups:
            return self._finish(result, [], None, None, NOT_FOUND, not_found=True,
                                reason="no report covers the planned lookups")
        top_k = max(MIN_PER_LOOKUP, min(MAX_PER_LOOKUP, MAX_SOURCES // len(lookups)))
        sources: list[dict] = []
        self._gather(lookups, top_k, sources, result)
        if not sources:
            return self._finish(result, sources, None, None, NOT_FOUND, not_found=True, reason="nothing retrieved")

        # 3. extract (the answer too, when there is nothing to calculate)
        direct = not calculations
        extract = self._extract(question, variables, sources, 1, direct, result)
        candidates = extract["candidates"]

        # 4. one retry for missing variables
        _, missing = resolve(variables, candidates, sources)
        if missing:
            wanted = {m.get("name"): m for m in extract["missing"] if isinstance(m, dict)}
            retry_vars = [v for v in variables if v["name"] in missing]
            before = len(sources)
            for v in retry_vars:
                hint = wanted.get(v["name"]) or {}
                if hint.get("table_id"):
                    parts = [p for p in self.tools.get_table(str(hint["table_id"]))
                             if p["id"] not in {s["id"] for s in sources}]
                    sources.extend(parts)
                    result["steps"].append({"step": "get_table", "table_id": hint["table_id"],
                                            "pages": [p["metadata"]["pdf_page"] for p in parts]})
                elif hint.get("query"):
                    self._gather([(hint["query"], v["company"], fy) for fy in self._reports_for(v)],
                                 RETRY_TOP_K, sources, result, cap=MAX_SOURCES + 3 * RETRY_TOP_K)
            if len(sources) > before:
                second = self._extract(question, retry_vars, sources, before + 1, False, result,
                                       step="retry extract")
                candidates += second["candidates"]
                direct = False  # the first extract's answer was written without these values

        # 5. resolve
        resolved, missing = resolve(variables, candidates, sources)
        result["steps"].append({"step": "resolve", "values": resolved, "missing": missing})
        if not resolved:
            return self._finish(result, sources, None, None, NOT_FOUND, not_found=True,
                                reason="no value found in the sources")

        # 6. calculate
        results = {}
        for calc in calculations:
            try:
                out = calculate(calc["expression"],
                                {**{n: (number(v["value"]), v.get("unit")) for n, v in resolved.items()},
                                 **{n: (r["value"], r["unit"]) for n, r in results.items()}},
                                calc.get("unit"))
            except CalculationError as error:
                result["steps"].append({"step": "calculate", "name": calc.get("name"),
                                        "expression": calc["expression"], "error": str(error)})
                continue
            results[calc.get("name") or f"calc{len(results) + 1}"] = out
            result["steps"].append({"step": "calculate", "name": calc.get("name"), **out})

        value, unit = self._headline(plan.get("final"), resolved, results, variables)

        # 7. answer: the extract step's when nothing was calculated or explained, else compose
        notes = any(v["notes"] for v in resolved.values())
        if direct and not notes and not missing and extract.get("answer") is not None:
            if extract.get("not_found"):
                return self._finish(result, sources, None, None, NOT_FOUND, not_found=True,
                                    reason="model found no answer in the sources")
            return self._finish(result, sources, value, unit, extract["answer"])
        composed = self._compose(question, variables, resolved, results, missing, result)
        if composed.get("not_found"):
            return self._finish(result, sources, None, None, NOT_FOUND, not_found=True,
                                reason="values found do not answer the question")
        answer = str(composed.get("answer") or "")
        return self._finish(result, sources, value, unit, add_notes(answer, variables, resolved))

    def _extract(self, question, variables, sources, first_number, direct, result, step="extract") -> dict:
        """Show sources[first_number - 1:] as passages S<first_number>...; the earlier ones
        were shown in a previous call. Values are verified against all sources."""
        passages = sources[first_number - 1:]
        system = EXTRACT_PROMPT.format(answer_rule=EXTRACT_ANSWER_RULE if direct else "",
                                       answer_field=EXTRACT_ANSWER_FIELD if direct else "")
        listing = "\n".join(f"- {v['name']}: {v.get('metric')} | {v.get('company')} | {v.get('period')}"
                            f" | basis wanted: {v.get('basis') or 'n/a'} | look in: {self._where(v)}"
                            for v in variables)
        context = "\n\n".join(format_source(first_number + i, p) for i, p in enumerate(passages))
        data = self._ask(system, f"Passages:\n\n{context}\n\nQuestion: {question}\n\nVariables:\n{listing}",
                         result, step)
        candidates = []
        for c in data.get("candidates") or []:
            if isinstance(c, dict):
                source = c.get("source")
                if isinstance(source, str):
                    source = int(re.sub(r"\D", "", source) or 0)
                candidates.append({**c, "value": number(c.get("value")), "source": source})
        candidates = verify_sources(candidates, sources)  # each value checked against its passage
        missing = [m for m in data.get("missing") or [] if isinstance(m, dict)]
        result["steps"].append({"step": step, "passages": len(passages), "candidates": candidates,
                                "missing": missing})
        return {"candidates": candidates, "missing": missing, "answer": data.get("answer"),
                "not_found": bool(data.get("not_found"))}

    def _where(self, var: dict) -> str:
        reports = self._reports_for(var)
        period = var.get("period")
        return ", ".join(f"{var.get('company')} {fy} report" + (" (own year)" if fy == period else
                                                                 " (comparative column for the previous year)")
                         for fy in reports) or "-"

    def _compose(self, question, variables, resolved, results, missing, result) -> dict:
        lines = []
        for v in variables:
            r = resolved.get(v["name"])
            if r is None:
                continue
            lines.append(f"- {v['name']} ({v.get('metric')}, {v.get('company')} {v.get('period')}): "
                         f"{r['value']} {r.get('unit') or ''} [S{r['source']}]"
                         + (f" | basis: {r['basis']}" if r.get("basis") else "")
                         + "".join(f" | note: {n}" for n in r["notes"]))
        for name, out in results.items():
            inputs = ", ".join(f"{n}" for n in out["inputs"])
            lines.append(f"- {name} = {out['expression']} = {out['value']:.6g} {out['unit'] or ''} (inputs: {inputs})")
        ranking = rank_results(results)
        if ranking:
            lines.append(f"- ranking (computed, highest first): {ranking}")
        if missing:
            lines.append(f"- not found in the sources: {', '.join(missing)}")
        data = self._ask(COMPOSE_PROMPT, f"Question: {question}\n\nValues:\n" + "\n".join(lines), result,
                         "compose", 1500)
        result["steps"].append({"step": "compose", "input": lines})
        return data

    @staticmethod
    def _headline(final, resolved, results, variables):
        if final in results:
            return results[final]["value"], results[final]["unit"]
        if final in resolved:
            v = resolved[final]
            return (v["value"], v.get("unit")) if isinstance(v["value"], (int, float)) else (None, None)
        if len(results) == 1:
            out = next(iter(results.values()))
            return out["value"], out["unit"]
        if not results and len(resolved) == 1:
            v = next(iter(resolved.values()))
            return (v["value"], v.get("unit")) if isinstance(v["value"], (int, float)) else (None, None)
        return None, None

    def _finish(self, result, sources, value, unit, answer, not_found=False, reason=""):
        result["sources"] = [{"id": s["id"], "score": s.get("score", 0.0),
                              **{k: s["metadata"].get(k) for k in ("company", "fiscal_year", "pdf_page",
                                                                  "printed_page", "section")}}
                             for s in sources]
        result["retrieval_s"] = round(result["retrieval_s"], 2)
        result["llm_s"] = round(result["llm_s"], 2)
        if not_found:
            return {**result, "answer": NOT_FOUND, "value": None, "unit": None, "not_found": True,
                    "citations": [], "invalid_markers": [], "uncited": False, "reason": reason}
        text, citations, invalid = resolve_markers(answer, sources)
        return {**result, "answer": text, "value": value, "unit": unit, "not_found": False,
                "citations": citations, "invalid_markers": invalid, "uncited": not citations, "reason": reason}
