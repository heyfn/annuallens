"""Turn a table grid into columns + rows, and write a text summary for embedding."""
import re

MAX_SUMMARY_ROWS = 15

# Header cells that name a period: "2024", "2023-24", "2023–2024", "FY24", "FY 2024",
# "FY2023-24", "Fiscal 2024", "As at March 31, 2024", "Year ended March 31, 2024".
YEAR_CELL = re.compile(
    r"(?:(?:fy|fiscal)\s?'?\d{2}(?:\d{2})?(?:\s*[-–]\s*\d{2,4})?"
    r"|(?:19|20)\d{2}(?:\s*[-–/]\s*(?:19|20)?\d{2})?"
    r"|(?:as (?:at|on|of)\s+|year ended\s+)?[a-z]+\.? \d{1,2},? (?:19|20)\d{2})",
    re.IGNORECASE,
)
# Amount cells: "26,248", "(7)", "-1,234.5", "12.5%", and nil markers "-" / "–".
AMOUNT_CELL = re.compile(r"\(?[-–]?\s?[\d,]*\d(?:\.\d+)?\)?%?")
NIL_CELL = re.compile(r"[-–—]")
# Unit lines: "(In ₹ crore)", "(₹ in crore)", "(In ₹ crore, except per share data)", or a
# fragment like "(In" when Docling splits the line across cells.
UNIT_CELL = re.compile(r"\(\s*(?:in\b|₹|rs\.?|inr|usd|\$).*|.*\b(?:crore|lakh|million|billion)\b.*\)?",
                       re.IGNORECASE)


# Spaces Docling leaves next to a thousands or decimal separator: "2, 59, 286", "26 . 5".
NUMBER_GAP = re.compile(r"(?<=\d)\s+(?=[,.]\s*\d)|(?<=\d[,.])\s+(?=\d)")


def clean(cell: str | None) -> str:
    return " ".join((cell or "").split())


def join_number(cell: str) -> str:
    """'2, 59, 286' -> '2,59,286'. Only when the result is one amount, so text such as
    'Notes 3, 4' is left alone. Spaces without a separator ('58 2') are ambiguous: kept."""
    joined = NUMBER_GAP.sub("", NUMBER_GAP.sub("", cell))  # twice: "26 . 5" has a gap each side
    return joined if joined != cell and AMOUNT_CELL.fullmatch(joined) else cell


def is_year_row(row: list[str]) -> bool:
    """Unlabeled row of period names, e.g. ['', '', '2024', '2023']: part of the header."""
    cells = [c for c in row[1:] if c]
    return not row[0] and bool(cells) and all(YEAR_CELL.fullmatch(c) for c in cells)


def is_total_candidate(row: list[str]) -> bool:
    """Unlabeled row of amounts, e.g. ['', '', '26,248', '24,108']: usually a subtotal.

    Flagged rather than labelled: whether it is a total, and of what, is left to the reader.
    """
    cells = [c for c in row[1:] if c]
    return (not row[0] and not is_year_row(row) and any(AMOUNT_CELL.fullmatch(c) for c in cells)
            and all(AMOUNT_CELL.fullmatch(c) or NIL_CELL.fullmatch(c) for c in cells))


SIGNATURE_CELL = re.compile(r"\bDIN\b|Membership No|on behalf of the Board|Firm'?s Registration No",
                            re.IGNORECASE)


def is_signature_block(grid: list[list[str]]) -> bool:
    """Signatories laid out in a grid (names, DINs, firm registration): no amounts at all.

    Requires a signature marker AND no amount cells, so a financial table that merely
    mentions the Board is kept.
    """
    cells = [clean(c) for row in grid for c in row if clean(c)]
    return (any(SIGNATURE_CELL.search(c) for c in cells)
            and not any(AMOUNT_CELL.fullmatch(c) and not YEAR_CELL.fullmatch(c) for c in cells))


def is_unit_row(row: list[str]) -> bool:
    cells = [c for c in row if c]
    return bool(cells) and all(UNIT_CELL.fullmatch(c) for c in cells)


def has_amounts(row: list[str]) -> bool:
    return any(AMOUNT_CELL.fullmatch(c) and not YEAR_CELL.fullmatch(c) for c in row[1:] if c)


def grid_to_table(grid: list[list[str]], header_rows: int = 1) -> tuple[list[str], list[dict], str]:
    """Split a 2-D grid of cell strings into (columns, rows, units).

    - Leading unit rows ("(In ₹ crore)") are removed and returned as `units`. Docling often
      marks the unit line as the only header row.
    - Header = the rows the parser marked as header (or, if those were all unit rows, the
      first row when it holds no amounts), extended downward over (a) year rows
      ['', '2024', '2023'] and (b) rows repeating the header's first cell ("Particulars"),
      which is how Docling writes the extra rows of a multi-row header.
    - Multi-row headers are joined per column ("Year ended March 31, / 2024").
    - Stray spaces inside numbers are removed ("2, 59, 286" -> "2,59,286").
    - Empty rows are dropped. Each row is {"cells": [...], "is_total_candidate": bool}.
    """
    grid = [[join_number(clean(c)) for c in row] for row in grid]
    grid = [row for row in grid if any(row)]
    if not grid:
        return [], [], ""

    width = max(len(row) for row in grid)
    grid = [row + [""] * (width - len(row)) for row in grid]

    units = []
    while grid and is_unit_row(grid[0]):
        units.append(" ".join(dict.fromkeys(c for c in grid[0] if c)))
        grid = grid[1:]
        header_rows -= 1
    if not grid:
        return [], [], " ".join(units)

    if header_rows < 1:
        header_rows = 0 if has_amounts(grid[0]) else 1
    header_rows = min(header_rows, len(grid))
    while header_rows < len(grid):
        row = grid[header_rows]
        repeats_header = header_rows > 0 and row[0] and row[0] == grid[0][0] and not has_amounts(row)
        if is_year_row(row) or repeats_header:
            header_rows += 1
        else:
            break

    columns = []
    for col in range(width):
        parts = []
        for row in grid[:header_rows]:
            if row[col] and row[col] not in parts:
                parts.append(row[col])
        columns.append(" / ".join(parts) or f"col_{col}")
    rows = [{"cells": row, "is_total_candidate": is_total_candidate(row)} for row in grid[header_rows:]]
    return columns, rows, " ".join(units)


def summarize_table(columns: list[str], rows: list[dict], *, company: str, fiscal_year: str,
                    section: str, pdf_page: int, printed_page: str | None = None,
                    caption: str = "", units: str = "") -> str:
    """Deterministic, LLM-free text for embedding: context line, column names, then rows as text.

    Row labels (first column) carry most of the searchable meaning in financial tables
    ("Revenue from operations", "Attrition %"), so every row is written out up to a cap.
    """
    where = f"page {printed_page}" if printed_page else f"PDF page {pdf_page}"
    lines = [f"Table from {company} {fiscal_year} annual report, section '{section}', {where}."]
    if caption:
        lines.append(f"Caption: {caption}")
    if units:
        lines.append(f"Units: {units}")
    lines.append("Columns: " + " | ".join(columns))
    for row in rows[:MAX_SUMMARY_ROWS]:
        lines.append(" | ".join(c for c in row["cells"] if c))
    if len(rows) > MAX_SUMMARY_ROWS:
        labels = [row["cells"][0] for row in rows[MAX_SUMMARY_ROWS:] if row["cells"][0]]
        lines.append(f"... {len(rows) - MAX_SUMMARY_ROWS} more rows: " + "; ".join(labels))
    return "\n".join(lines)
