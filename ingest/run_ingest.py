"""Parse every PDF in data/raw into data/processed/<Company>_<FY>.json.

Docling's raw output is cached in data/cache/docling/<Company>_<FY>/ in batches of 25
pages. A crash loses at most one batch; running the same command again resumes. The
printed-page map is cached there too (printed_pages.json, keyed on the PDF's hash).
Rebuilding chunks after a code change reads the cache and takes seconds.

Progress is printed and appended to data/processed/ingest.log.

Usage:
    python -m ingest.run_ingest                 # all PDFs, skip ones already processed
    python -m ingest.run_ingest --force         # rebuild output (uses the Docling cache)
    python -m ingest.run_ingest --reparse       # run Docling again, then rebuild output
    python -m ingest.run_ingest data/raw/tcs_FY24.pdf
"""
import argparse
import json
import time
from datetime import datetime
from pathlib import Path

from ingest.chunker import MAX_CHUNK_CHARS, build_chunks
from ingest.metadata import parse_filename
from ingest.pages import cached_printed_pages
from ingest.parse_pdf import parse_pdf
from ingest.quality import FLAG_SHARE, report_texts, text_quality

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = ROOT / "data" / "processed"
CACHE_DIR = ROOT / "data" / "cache" / "docling"
LOG_PATH = OUT_DIR / "ingest.log"


def log(message: str) -> None:
    """Print and append to data/processed/ingest.log with a timestamp."""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}"
    print(line, flush=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def ingest_file(pdf_path: Path, out_dir: Path = OUT_DIR, force: bool = False,
                reparse: bool = False) -> Path | None:
    company, fiscal_year = parse_filename(pdf_path)
    name = f"{company.replace(' ', '')}_{fiscal_year}"
    out_path = out_dir / f"{name}.json"
    if out_path.exists() and not (force or reparse):
        log(f"skip {pdf_path.name} (already processed)")
        return None

    log(f"start {pdf_path.name}")
    start = time.perf_counter()
    elements, parser, docling_seconds = parse_pdf(pdf_path, CACHE_DIR / name, reparse, log)
    printed_pages = cached_printed_pages(pdf_path, CACHE_DIR / name / "printed_pages.json")
    chunks, tables = build_chunks(elements, company=company, fiscal_year=fiscal_year,
                                  printed_pages=printed_pages)
    build_seconds = round(time.perf_counter() - start, 1)
    quality = text_quality(report_texts(chunks, tables))
    if quality["flagged"]:
        log(f"WARNING {pdf_path.name}: {quality['suspicious_share']:.2%} of characters are glyph "
            f"debris (over {FLAG_SHARE:.1%}); the text layer is likely corrupted, numbers "
            f"cannot be trusted. Try another copy of the PDF.")

    record = {
        "source_file": pdf_path.name,
        "company": company,
        "fiscal_year": fiscal_year,
        "parser": parser,
        "chunk_max_chars": MAX_CHUNK_CHARS,
        "num_pages": len(printed_pages),
        "printed_pages_found": sum(1 for p in printed_pages.values() if p),
        # Kept so a citation can be checked against the PDF and gaps are visible.
        "printed_pages": {str(k): v for k, v in printed_pages.items()},
        "docling_seconds": docling_seconds,  # time of the original Docling parse
        "build_seconds": build_seconds,      # this run, including any cache load
        "text_quality": quality,             # glyph-debris check (ingest/quality.py)
        "chunks": chunks,
        "tables": tables,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"done {pdf_path.name}: {len(chunks)} chunks, {len(tables)} tables, "
        f"{record['num_pages']} pages ({record['printed_pages_found']} with printed numbers), "
        f"{parser}, glyph debris {quality['suspicious_share']:.3%}"
        f"{' FLAGGED' if quality['flagged'] else ''}, Docling {docling_seconds}s, "
        f"this run {build_seconds}s -> {out_path.name}")
    return out_path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdfs", nargs="*", type=Path, help="PDF files (default: every PDF in data/raw)")
    ap.add_argument("--force", action="store_true", help="rebuild output, reusing the Docling cache")
    ap.add_argument("--reparse", action="store_true", help="ignore the Docling cache and parse again")
    args = ap.parse_args()

    pdfs = args.pdfs or sorted(RAW_DIR.glob("*.pdf"))
    if not pdfs:
        log(f"No PDFs found. Put annual reports in {RAW_DIR}, named like tcs_FY24.pdf")
        return
    for pdf in pdfs:
        ingest_file(pdf, force=args.force, reparse=args.reparse)


if __name__ == "__main__":
    main()
