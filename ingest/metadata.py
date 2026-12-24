"""Company / fiscal-year detection from file names."""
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
