"""Printed page numbers (as shown in the report) vs PDF page numbers (position in the file).

Citations show the printed page, because that is what a reader finds in the report.
The UI opens the PDF at pdf_page, because viewers address pages by position.
"""
import hashlib
import json
import re
from pathlib import Path

# Bump when the detection rule changes, so cached maps are recomputed (see cached_printed_pages).
DETECTOR_VERSION = 1
BAND = 0.10          # look in the top / bottom 10% of the page
LINE_TOLERANCE = 3   # words whose tops differ by <= 3pt are on the same line
MAX_PAGE_NUMBER = 1500
PAGE_NUMBER = re.compile(r"\d{1,4}")
NUMERIC_CELL = re.compile(r"[\d,.()%\-–—]+")  # "24,095", "(7)", "–", "2023-24"


def _lines(words: list[dict]) -> list[list[dict]]:
    """Group words into lines by vertical position, each line sorted left to right."""
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: w["top"]):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= LINE_TOLERANCE:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _as_page_number(text: str) -> int | None:
    if not PAGE_NUMBER.fullmatch(text):
        return None
    n = int(text)
    if n < 1 or n > MAX_PAGE_NUMBER:  # rules out years like 2024
        return None
    return n


def _looks_like_table_row(line: list[dict]) -> bool:
    """A footer has at most a page number and a year among its words; a table row is mostly numbers."""
    numeric = sum(1 for w in line if NUMERIC_CELL.fullmatch(w["text"]))
    return len(line) > 3 and numeric * 2 > len(line)


def _from_line(line: list[dict]) -> str | None:
    """Page number(s) at the left and/or right end of one line."""
    if _looks_like_table_row(line):
        return None
    left = _as_page_number(line[0]["text"])
    right = _as_page_number(line[-1]["text"]) if len(line) > 1 else None
    if left and right:
        # Two-page spread: left page n, right page n + 1. Anything else is ambiguous.
        return f"{left}-{right}" if right == left + 1 else None
    found = left or right
    return str(found) if found else None


def printed_page_from_words(words: list[dict], page_height: float) -> str | None:
    """Detect the printed page label from pdfplumber word boxes; None if not found.

    Only the outermost line of the footer band (then the header band) is used: table rows
    or signature blocks just above the footer often end in numbers too. The two bands must
    not disagree, and nothing is inferred from neighbouring pages.
    """
    bottom = [w for w in words if w["top"] > page_height * (1 - BAND)]
    top = [w for w in words if w["bottom"] < page_height * BAND]
    from_bottom = _from_line(_lines(bottom)[-1]) if bottom else None
    from_top = _from_line(_lines(top)[0]) if top else None
    if from_bottom and from_top and from_bottom != from_top:
        return None
    return from_bottom or from_top


def detect_printed_pages(pdf_path: str | Path) -> dict[int, str | None]:
    """Map pdf_page (1-based) -> printed page label for every page in the file."""
    import pdfplumber

    result = {}
    with pdfplumber.open(str(pdf_path)) as pdf:
        for pdf_page, page in enumerate(pdf.pages, start=1):
            result[pdf_page] = printed_page_from_words(page.extract_words(), page.height)
    return result


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def cached_printed_pages(pdf_path: str | Path, cache_path: Path,
                         detect=detect_printed_pages) -> dict[int, str | None]:
    """detect_printed_pages, saved to cache_path and reused while the PDF and the detector
    are unchanged.

    The pdfplumber pass over a 500-page report takes 1-3 minutes, which dominated rebuilds
    from the Docling cache. The cache is keyed on the PDF's SHA-256, not its name, so a
    replaced file (TCS FY25 was swapped for the exchange copy) can never reuse a stale map.
    """
    sha = file_sha256(pdf_path)
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if cached.get("pdf_sha256") == sha and cached.get("detector_version") == DETECTOR_VERSION:
            return {int(k): v for k, v in cached["pages"].items()}
    pages = detect(pdf_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_name(cache_path.name + ".tmp")
    tmp.write_text(json.dumps({"pdf_sha256": sha, "detector_version": DETECTOR_VERSION,
                               "pages": {str(k): v for k, v in pages.items()}}), encoding="utf-8")
    tmp.replace(cache_path)
    return pages


def citation_label(company: str, fiscal_year: str, printed_page: str | None, pdf_page: int) -> str:
    """Human-facing citation. Falls back to the PDF page, clearly marked, when no printed number."""
    if printed_page:
        prefix = "pp." if "-" in printed_page else "p."
        return f"{company} {fiscal_year}, {prefix} {printed_page}"
    return f"{company} {fiscal_year}, PDF p. {pdf_page}"


def pdf_link(source_file: str, pdf_page: int) -> str:
    """Link that opens the PDF at the right page (#page= is supported by browser viewers)."""
    return f"{source_file}#page={pdf_page}"
