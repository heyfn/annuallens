"""PDF -> flat list of elements (heading / text / table), each with its page number.

Docling does the layout and table-structure work. Everything downstream only sees
the element dicts produced here, so chunking can be tested without running Docling.
"""
import json
import re
import time
from pathlib import Path

from docling_core.types.doc import DocItemLabel, DoclingDocument, PictureItem, TableItem, TextItem

HEADING_LABELS = {DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER}
SKIP_LABELS = {DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER}  # page headers added separately
MAX_HEADING_CHARS = 120


def looks_like_heading(text: str) -> bool:
    """Docling sometimes labels bold numbers or long bold sentences as headers; reject those."""
    if not text or len(text) > MAX_HEADING_CHARS:
        return False
    letters = sum(ch.isalpha() for ch in text)
    return letters >= 3 and letters / len(text) > 0.5


def table_grid(item: TableItem) -> tuple[list[list[str]], int]:
    """Return the cell grid and how many leading rows are column headers."""
    grid = [[cell.text for cell in row] for row in item.data.grid]
    header_rows = 0
    for row in item.data.grid:
        if row and all(cell.column_header for cell in row if cell.text.strip()):
            header_rows += 1
        else:
            break
    return grid, max(header_rows, 1)


def top_of(doc: DoclingDocument, prov) -> float | None:
    """Top edge of an item as a fraction of page height (0 = top of page)."""
    page = doc.pages.get(prov.page_no)
    if page is None or not page.size.height:
        return None
    height = page.size.height
    return round(prov.bbox.to_top_left_origin(page_height=height).t / height, 3)


def in_picture(doc: DoclingDocument, item) -> bool:
    """True if the item sits anywhere under a picture in Docling's document tree."""
    parent = item.parent
    while parent is not None:
        node = parent.resolve(doc)
        if isinstance(node, PictureItem):
            return True
        parent = getattr(node, "parent", None)
    return False


def docling_to_elements(doc: DoclingDocument) -> list[dict]:
    """Walk the document body in reading order, then add page headers.

    Page headers (e.g. "Consolidated Financial Statements") come back as 'page_header'
    elements: the chunker turns them into each chunk's document_part. Page footers are
    dropped; printed page numbers are read separately (ingest/pages.py). Headings carry
    `top` (position on the page), used to recognise headings repeated at the top of pages.
    """
    elements = []
    # traverse_pictures: Docling nests text it finds inside a figure under the picture (a
    # CEO letter's signature "Best regards, K Krithivasan ..." is a caption child of the
    # signature image), and iterate_items skips picture children by default.
    for item, _level in doc.iterate_items(traverse_pictures=True):
        if not getattr(item, "prov", None) or isinstance(item, PictureItem):
            continue
        page = item.prov[0].page_no

        if isinstance(item, TableItem):
            grid, header_rows = table_grid(item)
            caption = item.caption_text(doc) if hasattr(item, "caption_text") else ""
            elements.append({"kind": "table", "page": page, "grid": grid,
                             "header_rows": header_rows, "caption": caption})
        elif isinstance(item, TextItem):
            if item.label in SKIP_LABELS:
                continue
            text = re.sub(r"\s+", " ", item.text).strip()
            if not text:
                continue
            # A heading inside a figure is the graphic's title, not a report section.
            if item.label in HEADING_LABELS and looks_like_heading(text) and not in_picture(doc, item):
                elements.append({"kind": "heading", "page": page, "text": text,
                                 "top": top_of(doc, item.prov[0])})
            else:
                elements.append({"kind": "text", "page": page, "text": text,
                                 "label": item.label.value})

    # Page headers live in Docling's furniture layer, outside the body walk above.
    for item in doc.texts:
        if item.label == DocItemLabel.PAGE_HEADER and item.prov:
            text = re.sub(r"\s+", " ", item.text).strip()
            if text:
                elements.append({"kind": "page_header", "page": item.prov[0].page_no, "text": text})
    return elements


def make_converter():
    """Build a Docling converter for born-digital PDFs. OCR is off: annual reports have a
    text layer. ACCURATE table mode is kept on purpose (DECISIONS.md, entry 18)."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    return converter


def pdfplumber_elements(pdf_path: str | Path) -> list[dict]:
    """Fallback when Docling fails on a file: page text plus pdfplumber tables, no headings.

    Without headings every chunk lands in one section per page, so this is a last resort.
    """
    import pdfplumber

    elements = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            text = re.sub(r"\s+", " ", page.extract_text() or "").strip()
            if text:
                elements.append({"kind": "text", "page": page_no, "text": text, "label": "text"})
            for grid in page.extract_tables():
                elements.append({"kind": "table", "page": page_no, "grid": grid,
                                 "header_rows": 1, "caption": ""})
    return elements


BATCH_PAGES = 25
BATCH_FILE = re.compile(r"pages_(\d{4})-(\d{4})\.docling\.json")


def batch_name(first: int, last: int) -> str:
    return f"pages_{first:04d}-{last:04d}"


def finished_batches(cache_dir: Path) -> list[tuple[int, int, Path]]:
    """Cached batches as (first_page, last_page, path), sorted.

    A batch counts only when its .meta.json exists: it is written last, so a crash while
    saving the document leaves the batch to be redone rather than half-read.
    """
    out = []
    for path in cache_dir.glob("pages_*.docling.json"):
        match = BATCH_FILE.fullmatch(path.name)
        if match and path.with_name(path.name.replace(".docling.json", ".meta.json")).exists():
            out.append((int(match.group(1)), int(match.group(2)), path))
    return sorted(out)


def next_uncovered_page(batches: list[tuple[int, int, Path]], num_pages: int) -> int | None:
    covered = set()
    for first, last, _ in batches:
        covered.update(range(first, last + 1))
    return next((p for p in range(1, num_pages + 1) if p not in covered), None)


def write_atomic(path: Path, write) -> None:
    """write(tmp_path), then rename: the final name only ever holds a complete file."""
    tmp = path.with_name(path.name + ".tmp")
    write(tmp)
    tmp.replace(path)


def convert_in_batches(pdf_path: Path, cache_dir: Path, num_pages: int, log=print,
                       batch_pages: int = BATCH_PAGES) -> None:
    """Run Docling over every page not yet covered by a finished batch, saving each batch.

    A crash loses at most the batch in progress; the next run resumes after the last
    finished one. Progress (pages done, batch time, estimated time left) goes to log().
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    converter, run_pages, run_seconds = None, 0, 0.0
    while (first := next_uncovered_page(batches := finished_batches(cache_dir), num_pages)) is not None:
        next_cached = min((a for a, _, _ in batches if a > first), default=num_pages + 1)
        last = min(first + batch_pages - 1, next_cached - 1)  # never overlap a finished batch
        if converter is None:  # built only when there is work: model loading takes ~10-30 s
            converter = make_converter()
        start = time.perf_counter()
        doc = converter.convert(str(pdf_path), page_range=(first, last)).document
        seconds = round(time.perf_counter() - start, 1)

        base = cache_dir / batch_name(first, last)
        write_atomic(base.with_suffix(".docling.json"), lambda p: doc.save_as_json(p, ensure_ascii=False))
        write_atomic(base.with_suffix(".meta.json"),
                     lambda p: p.write_text(json.dumps({"docling_seconds": seconds})))

        run_pages += last - first + 1
        run_seconds += seconds
        done = sum(b - a + 1 for a, b, _ in finished_batches(cache_dir))
        eta = run_seconds / run_pages * (num_pages - done)
        log(f"{pdf_path.name}: pages {first}-{last} in {seconds:.0f}s | {done}/{num_pages} pages done "
            f"| ~{eta / 60:.0f} min left")


def load_batches(cache_dir: Path) -> tuple[list[dict], float]:
    """Elements of all finished batches in page order, plus the total Docling time."""
    elements, seconds = [], 0.0
    for first, last, path in finished_batches(cache_dir):
        elements += docling_to_elements(DoclingDocument.load_from_json(path))
        meta = path.with_name(path.name.replace(".docling.json", ".meta.json"))
        seconds += json.loads(meta.read_text())["docling_seconds"]
    return elements, round(seconds, 1)


def count_pages(pdf_path: Path) -> int:
    import pypdfium2

    pdf = pypdfium2.PdfDocument(str(pdf_path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def parse_pdf(pdf_path: str | Path, cache_dir: Path, reparse: bool = False, log=print
              ) -> tuple[list[dict], str, float]:
    """Return (elements, parser_name, docling_seconds). Falls back to pdfplumber if Docling raises.

    Batches already cached are reused; finished batches survive a Docling error too, so the
    next run picks up where this one stopped.
    """
    pdf_path = Path(pdf_path)
    if reparse:
        for path in cache_dir.glob("pages_*"):
            path.unlink()
    try:
        convert_in_batches(pdf_path, cache_dir, count_pages(pdf_path), log)
        elements, seconds = load_batches(cache_dir)
        return elements, "docling", seconds
    except Exception as exc:  # Docling failure on one file should not stop the run
        log(f"Docling failed on {pdf_path.name}: {exc!r}; falling back to pdfplumber")
        return pdfplumber_elements(pdf_path), "pdfplumber", -1.0
