"""Elements -> chunks. Chunks follow section headings and never cross a page boundary."""
import re

from ingest.metadata import section_category
from ingest.tables import grid_to_table, is_signature_block, summarize_table

# bge-small-en-v1.5 truncates at 512 tokens (~2000 chars of English). Stay under that.
MAX_CHUNK_CHARS = 1500
# Text chunks shorter than this are merged into the next chunk on the same page.
MIN_CHUNK_CHARS = 100
NO_SECTION = "(no heading)"
# A heading repeated at the top of this many pages (or 10% of pages, if more) is a running
# header: it names the part of the report, not a section.
RUNNING_HEADER_MIN_PAGES = 3

CONTD = re.compile(r"[\s\-–—:]*\(?\s*(?:contd|cont'd|continued)\.?\s*\)?\s*$", re.IGNORECASE)
UNIT_PHRASE = re.compile(r"\(\s*(?:in\b|₹)[^)]*\)?", re.IGNORECASE)
HEADER_WORD = re.compile(r"col_\d+|[a-z0-9]+")


def headers_match(a: list[str], b: list[str]) -> bool:
    """Same headers, allowing for how Docling varies them from page to page.

    Unit phrases are ignored ("(In ₹ crore) Total" = "Total"), and per column the words of
    one header must all appear in the other: "As at March 2024" matches "As at March 31,
    / 2024", and "Net assets" matches "Net assets / Amount (In ₹ crore)". Placeholder
    columns (col_3) only match placeholders, so a broken header never matches a real one.
    """
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        wx = set(HEADER_WORD.findall(UNIT_PHRASE.sub(" ", x).lower()))
        wy = set(HEADER_WORD.findall(UNIT_PHRASE.sub(" ", y).lower()))
        if not (wx <= wy or wy <= wx) or bool(wx) != bool(wy):
            return False
    return True


def strip_contd(heading: str) -> str:
    """'Consolidated Balance Sheet (contd.)' -> 'Consolidated Balance Sheet'."""
    return CONTD.sub("", heading).strip() or heading


def find_document_parts(elements: list[dict]) -> tuple[set[str], dict[int, str | None]]:
    """Return (running header texts, page -> document_part).

    Running headers are (a) Docling page headers and (b) headings that open many pages.
    Text containing 'annual report' (the report title) is not a part. A page with no
    running header keeps the part of the page before it.
    """
    per_page: dict[int, list[str]] = {}
    first_heading_pages: dict[str, set[int]] = {}
    seen_pages = set()
    for el in elements:
        page = el["page"]
        if el["kind"] == "page_header":
            # Rotated page numbers on landscape pages come back as page headers: skip them.
            if sum(ch.isalpha() for ch in el["text"]) >= 3:
                per_page.setdefault(page, []).append(strip_contd(el["text"]))
            continue
        if page in seen_pages:
            continue
        seen_pages.add(page)
        if el["kind"] == "heading":  # first body element on its page
            first_heading_pages.setdefault(strip_contd(el["text"]), set()).add(page)

    num_pages = max((el["page"] for el in elements), default=0)
    min_pages = max(RUNNING_HEADER_MIN_PAGES, num_pages // 10)
    running = {text for text, pages in first_heading_pages.items() if len(pages) >= min_pages}
    for text in running:
        for page in first_heading_pages[text]:
            per_page.setdefault(page, []).append(text)
    running |= {t for texts in per_page.values() for t in texts}
    running = {t for t in running if "annual report" not in t.lower()}

    parts, current = {}, None
    for page in range(1, num_pages + 1):
        candidates = [t for t in per_page.get(page, []) if t in running]
        if candidates:
            current = candidates[0]
        parts[page] = current
    return running, parts


def split_long(text: str, max_chars: int) -> list[str]:
    """Split on sentence ends, then on spaces, so no piece exceeds max_chars."""
    if len(text) <= max_chars:
        return [text]
    pieces, current = [], ""
    for sentence in text.replace(". ", ".\n").split("\n"):
        while len(sentence) > max_chars:  # one sentence longer than the limit
            cut = sentence.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and len(current) + 1 + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def merge_short_chunks(chunks: list[dict], min_chars: int) -> list[dict]:
    """Prepend each short text chunk to the next chunk on the same page.

    Short chunks are usually unit lines ("(₹ in crore)"), one-line notes or fragments: too
    little to retrieve on their own, but useful context for what follows. Merging into a
    table chunk keeps unit lines next to the table summary. A short chunk with no later
    chunk on its page is kept as is. Merges chain: two short chunks in a row both move on.
    """
    out: list[dict] = []
    carry: dict | None = None
    for chunk in chunks:
        if carry is not None:
            if carry["pdf_page"] == chunk["pdf_page"]:
                chunk = {**chunk, "text": f"{carry['text']}\n{chunk['text']}"}
            else:
                out.append(carry)
            carry = None
        if chunk["type"] == "text" and len(chunk["text"]) < min_chars:
            carry = chunk
        else:
            out.append(chunk)
    if carry is not None:
        out.append(carry)
    return out


def build_chunks(elements: list[dict], *, company: str, fiscal_year: str,
                 printed_pages: dict[int, str | None] | None = None,
                 max_chars: int = MAX_CHUNK_CHARS,
                 min_chars: int = MIN_CHUNK_CHARS) -> tuple[list[dict], list[dict]]:
    """Return (chunks, tables).

    Text chunks: consecutive paragraphs under the same heading on the same page, packed
    up to max_chars; text chunks under min_chars are merged into the next chunk on the page.
    Each table becomes one structured record plus one 'table' chunk whose text is the table
    summary, linked by table_id. A table that continues one on the previous page gets
    continues_table_id.

    Every chunk and table carries pdf_page, printed_page ("288", "42-43" or None) and
    document_part (the running page header, e.g. "Consolidated Financial Statements"),
    which is never used as the section.
    """
    printed_pages = printed_pages or {}
    running, parts = find_document_parts(elements)
    chunks, tables = [], []
    section = NO_SECTION
    buffer, buffer_page = [], None
    last_table = None  # most recent table, while nothing but headers/continuations follow it
    contd_page = None  # page where the current section was re-announced with "(contd.)"
    part_seen = None

    def base(page: int, kind: str) -> dict:
        return {"company": company, "fiscal_year": fiscal_year,
                "document_part": parts.get(page), "section": section,
                "section_category": section_category(section),
                "pdf_page": page, "printed_page": printed_pages.get(page), "type": kind}

    def flush():
        nonlocal buffer, buffer_page
        if buffer:
            for piece in split_long(" ".join(buffer), max_chars):
                chunk = base(buffer_page, "text")
                chunk["text"] = piece
                chunks.append(chunk)
        buffer, buffer_page = [], None

    for el in elements:
        if el["kind"] == "page_header":
            continue
        if parts.get(el["page"]) != part_seen:  # a new part of the report starts
            flush()
            part_seen = parts.get(el["page"])
            section, last_table = NO_SECTION, None

        if el["kind"] == "heading":
            heading = strip_contd(el["text"])
            if heading in running:
                continue  # running header: already recorded as document_part
            if heading != section:
                flush()
                section, last_table, contd_page = heading, None, None
            elif heading != el["text"]:  # same section, re-announced as "(contd.)"
                contd_page = el["page"]
        elif el["kind"] == "text":
            if buffer_page is not None and el["page"] != buffer_page:
                flush()
            if buffer and len(" ".join(buffer)) + len(el["text"]) + 1 > max_chars:
                flush()
            buffer.append(el["text"])
            buffer_page = el["page"]
            if len(el["text"]) >= min_chars:  # a unit line like "(₹ in crore)" is not a break
                last_table = None
        elif el["kind"] == "table":
            flush()
            if is_signature_block(el["grid"]):
                continue  # names and DINs of signatories laid out as a table: not data
            columns, rows, units = grid_to_table(el["grid"], el.get("header_rows", 1))
            if not rows:
                continue
            table_id = f"{company}_{fiscal_year}_T{len(tables):04d}".replace(" ", "")
            printed = printed_pages.get(el["page"])
            continues = None
            # Continued only on the next page, and only with evidence: the section was
            # re-announced with "(contd.)" on this page, or the headers repeat.
            if (last_table and last_table["pdf_page"] == el["page"] - 1
                    and len(last_table["columns"]) == len(columns)
                    and (contd_page == el["page"] or headers_match(last_table["columns"], columns))):
                continues = last_table["id"]
            table = {"id": table_id, "company": company, "fiscal_year": fiscal_year,
                     "document_part": parts.get(el["page"]), "section": section,
                     "pdf_page": el["page"], "printed_page": printed,
                     "caption": el.get("caption", ""), "units": units,
                     "continues_table_id": continues, "columns": columns, "rows": rows}
            tables.append(table)
            last_table = table

            chunk = base(el["page"], "table")
            chunk["table_id"] = table_id
            chunk["continues_table_id"] = continues
            chunk["text"] = summarize_table(columns, rows, company=company, fiscal_year=fiscal_year,
                                            section=section, pdf_page=el["page"],
                                            printed_page=printed, caption=el.get("caption", ""),
                                            units=units)
            chunks.append(chunk)
    flush()

    chunks = merge_short_chunks(chunks, min_chars)
    for i, chunk in enumerate(chunks):  # ids assigned last so they stay sequential after merging
        chunks[i] = {"id": f"{company}_{fiscal_year}_{i:05d}".replace(" ", ""), **chunk}
    return chunks, tables
