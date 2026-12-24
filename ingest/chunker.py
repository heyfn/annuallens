"""Elements -> chunks. Chunks follow section headings and never cross a page boundary."""
import hashlib
import re
from collections import Counter

from ingest.tables import YEAR_CELL, grid_to_table, is_signature_block, summarize_table

# bge-small-en-v1.5 truncates at 512 tokens (~2000 chars of English). Stay under that.
MAX_CHUNK_CHARS = 1500
# Text chunks shorter than this are merged into the next chunk on the same page.
MIN_CHUNK_CHARS = 100
NO_SECTION = "(no heading)"

# A heading is a running header (it names the part of the report, not a section) when it
# sits in the top band of at least RUNNING_HEADER_MIN_PAGES pages, and is in that band on
# at least RUNNING_HEADER_TOP_SHARE of the pages where it appears at all. Sub-headings that
# repeat ("Accounting policy", 25 pages) are never at the top; part names nearly always are.
RUNNING_HEADER_MIN_PAGES = 3
RUNNING_HEADER_TOP_SHARE = 0.8
TOP_BAND = 0.12
# A page carrying this many repeated page headers shows a navigation bar (Wipro prints all
# its tabs on every page): those headers say nothing about which part the page is in.
NAV_BAR_MIN_HEADERS = 3
MAX_PART_CHARS = 70

CONTD = re.compile(r"[\s\-–—:]*\(?\s*(?:contd|cont'd|continued)\.?\s*\)?\s*$", re.IGNORECASE)
UNIT_PHRASE = re.compile(r"\(\s*(?:in\b|₹)[^)]*\)?", re.IGNORECASE)
HEADER_WORD = re.compile(r"col_\d+|[a-z0-9]+")
# "(In ₹ crore)", "(` crore)" (TCS's rupee glyph), "(C in millions, except per share data)".
UNIT_WORD = re.compile(r"\b(?:crores?|lakhs?|millions?|billions?|thousands?)\b|^\(\s*in\b", re.IGNORECASE)
# The line under a signatory's name: "Partner", "Chairman", "Membership No.", "DIN: ...".
SIGNATORY_ROLE = re.compile(
    r"^(?:partner|chairman|chairperson|chief (?:executive|financial|operating)|company secretary"
    r"|(?:managing |whole[- ]time |executive |independent |non-executive )*director|ceo|cfo"
    r"|membership no|din|chartered accountants|for [^,]{0,60}\bllp|for and on behalf)\b(?!')",
    re.IGNORECASE)
MAX_ROLE_LINE_CHARS = 120  # a role line is short; a paragraph starting "Directors are" is not
# The auditor or board line above the names: "For Deloitte Haskins & Sells LLP".
SIGNATORY_FIRM = re.compile(r"^for\s+(?:and on behalf of\b|.{0,60}\b(?:llp|& co\.?|chartered accountants)\b)",
                            re.IGNORECASE)
# A role line Docling marked as a heading: "Company Secretary", "Chief Financial Officer".
ROLE_TITLE = re.compile(
    r"(?:company secretary|chief (?:executive|financial|operating) officer|chairman|chairperson|partner"
    r"|(?:managing |whole[- ]time |executive |independent |non-executive )*director|ceo|cfo)"
    r"(?:\s+(?:and|&)\s+[a-z ]{3,40})?(?:[\s,]+(?:din|membership no)\b.*)?",
    re.IGNORECASE)
# A page number printed next to the header: "70 Management Discussion and Analysis",
# "14 | Notice of the 44th Annual General Meeting". A trailing year ("..., 2024") is kept.
PAGE_NUMBER_EDGE = re.compile(r"^\d{1,4}\s*\|?\s+|\s+\|?\s*(?!(?:19|20)\d\d$)\d{1,4}$")
# The title of the financial statements, or of one primary statement, at the top of a page:
# "Standalone Financial Statements under Indian Accounting Standards (Ind AS) for the year...",
# "Consolidated Statements of Financial Position", "Consolidated Statement of Income",
# "Consolidated Balance Sheet". Wipro's IFRS statements follow the auditor's report with no
# running header, so without the statement titles they inherited the auditor's report as part.
PART_TITLE = re.compile(r"^(standalone|consolidated) (?:financial statements|statements? of|balance sheet)\b",
                        re.IGNORECASE)


def part_text(text: str) -> str:
    """Header text without '(contd.)' and without a page number at either end."""
    return PAGE_NUMBER_EDGE.sub("", strip_contd(text)).strip()


def header_key(text: str) -> str:
    """Compare headers ignoring case and spacing: 'Notes forming part of C onsolidated' and
    'NOTES FORMING PART OF CONSOLIDATED' are the same header."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def is_unit_label(text: str) -> bool:
    """A parenthesised unit line such as '(In ₹ crore)': never a section or a part."""
    return text.lstrip().startswith("(") and bool(UNIT_WORD.search(text))


def is_signatory(heading: str, next_text: str | None) -> bool:
    """A signatory's name (or the firm line above it) that Docling marked as a heading."""
    if SIGNATORY_FIRM.match(heading) or ROLE_TITLE.fullmatch(heading.strip()):
        return True
    return (len(heading.split()) <= 5 and next_text is not None
            and len(next_text) <= MAX_ROLE_LINE_CHARS
            and bool(SIGNATORY_ROLE.match(next_text.strip())))


def can_be_part(text: str) -> bool:
    """Rejects page numbers, the report title, unit lines, dates and long lines."""
    return (sum(ch.isalpha() for ch in text) >= 3 and len(text) <= MAX_PART_CHARS
            and "annual report" not in text.lower() and not is_unit_label(text)
            and not YEAR_CELL.fullmatch(text))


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
    """Return (running header keys, page -> document_part).

    Running headers are compared by header_key (case and spacing ignored) and come from:
    (a) Docling page headers, except navigation bars (pages showing NAV_BAR_MIN_HEADERS or
        more repeated headers), and
    (b) headings that sit in the top band of many pages (see RUNNING_HEADER_*), and
    (c) a title heading at the top of a page that opens the financial statements
        ("Standalone Financial Statements under Ind AS ..."), named by its first words, for
        reports that announce the part once instead of repeating it (Infosys FY25).
    Page numbers, the report title, unit lines and dates are never parts (can_be_part).
    A page header wins over a running heading on the same page. A page with no running
    header keeps the part of the page before it. The part's name is the header's most
    common spelling.
    """
    spellings: dict[str, Counter] = {}
    header_pages: dict[str, set[int]] = {}
    heading_pages: dict[str, set[int]] = {}
    heading_top_pages: dict[str, set[int]] = {}
    heading_title_pages: dict[str, set[int]] = {}
    per_page: dict[int, list[str]] = {}  # page -> candidate keys, page headers first

    for el in elements:
        if el["kind"] not in ("page_header", "heading"):
            continue
        text = part_text(el["text"])
        at_top = el.get("top") is not None and el["top"] < TOP_BAND
        title = PART_TITLE.match(text)
        if el["kind"] == "heading" and at_top and title:
            name = f"{title.group(1).capitalize()} Financial Statements"
            spellings.setdefault(header_key(name), Counter())[name] += 1
            heading_title_pages.setdefault(header_key(name), set()).add(el["page"])
        if not can_be_part(text):
            continue
        key = header_key(text)
        spellings.setdefault(key, Counter())[text] += 1
        if el["kind"] == "page_header":
            header_pages.setdefault(key, set()).add(el["page"])
            per_page.setdefault(el["page"], []).append(key)
        else:
            heading_pages.setdefault(key, set()).add(el["page"])
            if at_top:
                heading_top_pages.setdefault(key, set()).add(el["page"])

    repeated = {k for k, pages in header_pages.items() if len(pages) >= RUNNING_HEADER_MIN_PAGES}
    nav = set()
    for page, keys in per_page.items():
        if len(set(keys) & repeated) >= NAV_BAR_MIN_HEADERS:
            nav |= set(keys) & repeated
    running = (set(header_pages) - nav) | set(heading_title_pages)
    for key, pages in heading_title_pages.items():  # after the page headers of each page
        for page in pages:
            per_page.setdefault(page, []).append(key)
    for key, top in heading_top_pages.items():
        if (len(top) >= RUNNING_HEADER_MIN_PAGES
                and len(top) >= RUNNING_HEADER_TOP_SHARE * len(heading_pages[key])):
            running.add(key)
            for page in heading_pages[key]:
                per_page.setdefault(page, []).append(key)

    num_pages = max((el["page"] for el in elements), default=0)
    parts, current = {}, None
    for page in range(1, num_pages + 1):
        candidates = [k for k in per_page.get(page, []) if k in running]
        if candidates:
            current = spellings[candidates[0]].most_common(1)[0][0]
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
                "pdf_page": page, "printed_page": printed_pages.get(page), "type": kind}

    def flush():
        nonlocal buffer, buffer_page
        if buffer:
            for piece in split_long(" ".join(buffer), max_chars):
                chunk = base(buffer_page, "text")
                chunk["text"] = piece
                chunks.append(chunk)
        buffer, buffer_page = [], None

    body = [el for el in elements if el["kind"] != "page_header"]
    for i, el in enumerate(body):
        if parts.get(el["page"]) != part_seen:  # a new part of the report starts
            flush()
            part_seen = parts.get(el["page"])
            section, last_table = NO_SECTION, None

        if el["kind"] == "heading":
            heading = strip_contd(el["text"])
            if header_key(part_text(heading)) in running:
                continue  # running header: already recorded as document_part
            nxt = body[i + 1] if i + 1 < len(body) else None
            next_text = nxt["text"] if nxt and nxt["kind"] == "text" else None
            if is_unit_label(heading) or is_signatory(heading, next_text):
                continue  # "(In ₹ crore)", "Anand Subramanian" / "Partner": not a section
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
    seen: dict[str, int] = {}
    for i, chunk in enumerate(chunks):  # ids assigned last, after merging
        base = chunk_id(company, fiscal_year, chunk)
        seen[base] = seen.get(base, 0) + 1
        chunks[i] = {"id": base if seen[base] == 1 else f"{base}_{seen[base]}", **chunk}
    return chunks, tables


def chunk_id(company: str, fiscal_year: str, chunk: dict) -> str:
    """'TCS_FY25_p0014_3f9a1c02be': report, PDF page, and a hash of the chunk's type and text.

    Content-based, so a chunk keeps its id when chunks are added or removed elsewhere in the
    report, and the vector index re-embeds only chunks whose text changed (DECISIONS 48).
    Identical text on the same page gets _2, _3 ... in reading order."""
    digest = hashlib.sha1(f"{chunk['type']}\n{chunk['text']}".encode("utf-8")).hexdigest()[:10]
    return f"{company}_{fiscal_year}_p{chunk['pdf_page']:04d}_{digest}".replace(" ", "")
