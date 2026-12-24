"""Processed chunks -> documents for the indexes: index text + metadata.

The index text is built here, at index time, and is what both BM25 and the embedder see.
The stored chunk text (data/processed) is unchanged. Every document starts with a context
header (company, fiscal year, document part, section), because a chunk's own text rarely
names the company or the year, and bge-small truncates at 512 tokens: putting context first
means a long table loses its last rows, never its context.

Table documents are rebuilt from the structured table, not the stored summary, so they
always carry units, the column headers, the fiscal years those headers name, and the rows.
"""
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
MAX_TABLE_ROWS = 40  # rows written out in full; labels of the rest are listed

SCALE = re.compile(r"\b(crores?|lakhs?|millions?|billions?|thousands?)\b", re.IGNORECASE)
USD = re.compile(r"\busd\b|us\$|\$|\bu\.?s\.? dollars?\b", re.IGNORECASE)
# The rupee sign as it comes out of each report's fonts: ₹, ` (TCS), and C, H, I or K (Wipro:
# "(C in millions", "(H in million)", "I Million", "(K in millions)").
INR = re.compile(r"₹|`|\brs\.?|\binr\b|\bcrores?\b|\blakhs?\b"
                 r"|(?<![A-Za-z])(?-i:[CHIK])\s+(?:in\s+)?(?:millions?|crores?|lakhs?)\b",
                 re.IGNORECASE)

# Period names in column headers, mapped to Indian fiscal years (April-March).
FY_RANGE = re.compile(r"(?<!\d)20(\d\d)\s*[-–/]\s*(?:20)?(\d\d)(?!\d)")            # 2024-25, FY2024-25
FY_LABEL = re.compile(r"\b(?:FY|Fiscal)\s?'?(?:20)?(\d\d)\b(?!\s*[-–/]\s*\d)", re.IGNORECASE)  # FY25
DATED = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+20(\d\d)\b",
                   re.IGNORECASE)                                                  # March 31, 2025
YEAR = re.compile(r"(?<![\d,.])20(\d\d)(?![\d,])")                                 # 2025
EARLY_MONTHS = {"jan", "feb", "mar"}  # dates in Jan-Mar fall in the fiscal year ending that March


def canonical_units(text: str) -> str | None:
    """'(` crore)' -> 'INR crore'; '(C in millions, except per share data)' -> 'INR million'."""
    scale = SCALE.search(text or "")
    if not scale:
        return None
    word = scale.group(1).lower().rstrip("s")
    currency = "USD" if USD.search(text) else "INR" if INR.search(text) else ""
    return f"{currency} {word}".strip()


def table_units(table: dict) -> str | None:
    """Units stated on the table: its units line, else a unit phrase in a column header."""
    for text in [table.get("units", "")] + table["columns"]:
        units = canonical_units(text)
        if units:
            return units
    return None


def fiscal_years(texts: list[str]) -> list[str]:
    """Fiscal years named in column headers, in order of appearance: ['FY25', 'FY24']."""
    years = []
    for text in texts:
        hits = []  # (position, fiscal year) within this header

        def add(match, fy):
            if not any(a <= match.start() < b for a, b, _ in hits):  # inside a longer match
                hits.append((match.start(), match.end(), fy))

        for m in FY_RANGE.finditer(text):
            add(m, f"FY{m.group(2)}")
        for m in DATED.finditer(text):
            yy = int(m.group(2)) + (0 if m.group(1).lower() in EARLY_MONTHS else 1)
            add(m, f"FY{yy:02d}")
        for m in FY_LABEL.finditer(text):
            add(m, f"FY{m.group(1)}")
        for m in YEAR.finditer(text):
            add(m, f"FY{m.group(1)}")
        for _, _, fy in sorted(hits):
            if fy not in years:
                years.append(fy)
    return years


def context_header(chunk: dict) -> str:
    parts = [f"{chunk['company']} {chunk['fiscal_year']} annual report"]
    if chunk.get("document_part"):
        parts.append(chunk["document_part"])
    parts.append(f"Section: {chunk['section']}")
    return " | ".join(parts)


def table_text(chunk: dict, table: dict, report_units: str | None) -> str:
    lines = [context_header(chunk)]
    if table.get("caption"):
        lines.append(f"Table: {table['caption']}")
    units = table_units(table)
    if units:
        lines.append(f"Units: {units}")
    elif report_units:
        lines.append(f"Units: not stated on the table (report mostly uses {report_units})")
    years = fiscal_years(table["columns"])
    if years:
        lines.append("Years: " + ", ".join(years))
    lines.append("Columns: " + " | ".join(table["columns"]))
    rows = table["rows"]
    for row in rows[:MAX_TABLE_ROWS]:
        lines.append(" | ".join(c for c in row["cells"] if c))
    if len(rows) > MAX_TABLE_ROWS:
        labels = [r["cells"][0] for r in rows[MAX_TABLE_ROWS:] if r["cells"] and r["cells"][0]]
        lines.append(f"... {len(rows) - MAX_TABLE_ROWS} more rows: " + "; ".join(labels))
    return "\n".join(lines)


def report_default_units(tables: list[dict]) -> str | None:
    """The unit most of a report's tables state, e.g. 'INR million' for Wipro."""
    counts = Counter(u for u in (table_units(t) for t in tables) if u)
    return counts.most_common(1)[0][0] if counts else None


def report_documents(record: dict) -> list[dict]:
    """One document per chunk of a processed report: {id, text, metadata}."""
    tables = {t["id"]: t for t in record["tables"]}
    default_units = report_default_units(record["tables"])
    docs = []
    for chunk in record["chunks"]:
        if chunk["type"] == "table":
            text = table_text(chunk, tables[chunk["table_id"]], default_units)
        else:
            text = context_header(chunk) + "\n" + chunk["text"]
        docs.append({"id": chunk["id"], "text": text, "metadata": {
            # Chroma metadata cannot hold None.
            "company": chunk["company"], "fiscal_year": chunk["fiscal_year"],
            "pdf_page": chunk["pdf_page"], "printed_page": chunk["printed_page"] or "",
            "type": chunk["type"], "table_id": chunk.get("table_id") or "",
            "section": chunk["section"], "document_part": chunk["document_part"] or "",
            "source_file": record["source_file"]}})
    return docs


def load_documents(processed_dir: Path = PROCESSED_DIR) -> list[dict]:
    docs = []
    for path in sorted(processed_dir.glob("*.json")):
        docs += report_documents(json.loads(path.read_text(encoding="utf-8")))
    return docs
