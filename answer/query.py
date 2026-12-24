"""Question -> retrieval lookups, one per report, with no LLM.

    lookups("Compare attrition at Infosys and Wipro in FY24.", AVAILABLE)
    -> [Lookup("Compare attrition at Infosys in FY24.", "Infosys", "FY24"),
        Lookup("Compare attrition at Wipro in FY24.",  "Wipro",   "FY24")]

Rules:
  companies  the ones named (aliases allowed); none named -> every company in the corpus
             (covers "which of the three companies" and unknown companies, whose questions
             should end in "Not found" - the answer step decides that, not this one)
  years      fiscal years named ("FY25", "2024-25", "fiscal 2025", "March 31, 2025"); none
             named -> every year in the corpus. A year with no report of its own maps to the
             next year's report, which prints it as the comparative column (FY23 -> FY24).
             A year with neither (FY26, after the corpus) gives no lookup at all.
  query      with several companies, the list is rewritten to the one being looked up
             (DECISIONS 37); the raw question is used if there is no list to rewrite.
This is the Phase 3 baseline; the Phase 4 agent replaces it with LLM-planned sub-queries.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from retrieval.documents import fiscal_years
from retrieval.rewrite import per_company_query

PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"

COMPANY_ALIASES = {
    "Infosys": [r"Infosys"],
    "TCS": [r"TCS", r"Tata Consultancy Services"],
    "Wipro": [r"Wipro"],
}


@dataclass(frozen=True)
class Lookup:
    query: str
    company: str
    fiscal_year: str

    @property
    def filters(self) -> dict:
        return {"company": self.company, "fiscal_year": self.fiscal_year}


def available_reports(processed_dir: Path = PROCESSED_DIR) -> set[tuple[str, str]]:
    """{('Infosys', 'FY24'), ...} from data/processed/<Company>_<FY>.json."""
    reports = set()
    for path in processed_dir.glob("*_FY*.json"):
        company, fy = path.stem.rsplit("_", 1)
        reports.add((company, fy))
    return reports


def companies_named(question: str) -> list[str]:
    found = []
    for company, aliases in COMPANY_ALIASES.items():
        positions = [m.start() for a in aliases for m in re.finditer(rf"\b{a}\b", question)]
        if positions:
            found.append((min(positions), company))
    return [c for _, c in sorted(found)]


def report_year(fy: str, years: set[str]) -> str | None:
    """The report that holds figures for `fy`: its own, else the next year's (comparatives)."""
    if fy in years:
        return fy
    following = f"FY{int(fy[2:]) + 1:02d}"
    return following if following in years else None


def lookups(question: str, reports: set[tuple[str, str]]) -> list[Lookup]:
    corpus_companies = sorted({c for c, _ in reports})
    corpus_years = {fy for _, fy in reports}
    companies = companies_named(question) or corpus_companies
    named_years = fiscal_years([question])
    if named_years:
        years = []
        for fy in named_years:
            mapped = report_year(fy, corpus_years)
            if mapped and mapped not in years:
                years.append(mapped)
    else:
        years = sorted(corpus_years)
    result = []
    for company in companies:
        query = question
        if len(companies) > 1:
            try:
                query = per_company_query(question, company)
            except ValueError:
                pass
        for fy in years:
            if (company, fy) in reports:
                result.append(Lookup(query, company, fy))
    return result
