"""Company / fiscal-year detection from file names, and section categories."""
import re
from pathlib import Path

# Canonical display names. Keys are what may appear in a file name.
COMPANIES = {
    "infosys": "Infosys",
    "tcs": "TCS",
    "wipro": "Wipro",
    "hdfcbank": "HDFC Bank",
    "hdfc": "HDFC Bank",
}

# Ordered: the first match wins, so put specific phrases before general ones.
SECTION_CATEGORIES = [
    ("Risk factors", ["risk factor", "risk management", "key risks", "risks and concerns"]),
    ("Balance sheet", ["balance sheet", "statement of financial position"]),
    ("Profit and loss", ["profit and loss", "statement of profit", "income statement"]),
    ("Cash flow", ["cash flow"]),
    ("Notes to accounts", ["notes to the", "notes forming part", "significant accounting policies"]),
    ("Auditor's report", ["auditor", "audit report"]),
    ("Corporate governance", ["corporate governance"]),
    ("Directors' report", ["board's report", "boards' report", "directors' report", "directors report"]),
    ("Management discussion", ["management discussion", "management's discussion", "md&a"]),
    ("Human resources", ["human resource", "employee", "talent", "attrition", "workforce"]),
    ("Sustainability", ["sustainability", "esg", "business responsibility", "brsr"]),
    ("Shareholder information", ["shareholder information", "general shareholder"]),
]


def parse_filename(path: str | Path) -> tuple[str, str]:
    """Return (company, fiscal_year) from a name like 'tcs_FY24.pdf' or 'HDFC-Bank-fy2025.pdf'.

    Fiscal year is normalised to 'FY' + two digits (Indian FY24 = April 2023 to March 2024).
    """
    stem = Path(path).stem.lower()
    key = re.sub(r"[^a-z]", "", stem.split("fy")[0])
    company = COMPANIES.get(key)
    if company is None:
        raise ValueError(f"Unknown company in file name {Path(path).name!r}; known: {sorted(COMPANIES)}")

    match = re.search(r"fy[\s_-]?(?:20)?(\d{2})(?!\d)", stem)
    if match is None:
        raise ValueError(f"No fiscal year like 'FY24' in file name {Path(path).name!r}")
    return company, f"FY{match.group(1)}"


def section_category(heading: str) -> str:
    """Map a raw heading to a broad category used for filtering; 'Other' if none match."""
    h = heading.lower()
    for category, keywords in SECTION_CATEGORIES:
        if any(k in h for k in keywords):
            return category
    return "Other"
