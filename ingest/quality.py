"""Text-layer corruption check: how much of a report's text is glyph debris.

A PDF whose font has a broken character map gives glyph numbers instead of characters.
pdfplumber shows them as "(cid:1004)"; Docling turns them into the code point with that
number, e.g. U+03EC 'Ϭ' for the digit 0 (TCS FY25, first copy). English annual reports
have no Greek, Cyrillic, combining marks or private-use characters, so their share is a
cheap signal that the text, and the numbers in it, cannot be trusted.
"""
import re

SUSPICIOUS = re.compile(
    r"\(cid:\d+\)"            # pdfplumber: glyph with no character mapping
    r"|[\u02b0-\u036f]"       # spacing modifiers and combining marks
    r"|[\u0370-\u03ff]"       # Greek and Coptic (where Calibri's digit glyphs land)
    r"|[\u0400-\u04ff]"       # Cyrillic
    r"|[\ue000-\uf8ff]"       # private use area (symbol-font glyphs)
    r"|\ufffd"                # replacement character
)
# Share of characters above which a report is flagged. Measured (DECISIONS.md, 20): clean
# reports 0.000-0.005%, the broken TCS FY25 copy 0.68%. 0.1% sits ~7x below the broken copy
# and ~20x above the cleanest-but-noisiest clean one.
FLAG_SHARE = 0.001


def text_quality(texts: list[str], flag_share: float = FLAG_SHARE) -> dict:
    """Suspicious characters ((cid:N) counted as one) over all characters of the texts."""
    total = sum(len(t) for t in texts)
    suspicious = sum(len(SUSPICIOUS.findall(t)) for t in texts)
    share = suspicious / total if total else 0.0
    return {"suspicious_chars": suspicious, "total_chars": total,
            "suspicious_share": round(share, 5), "flagged": share > flag_share}


def report_texts(chunks: list[dict], tables: list[dict]) -> list[str]:
    """Every string a reader could see: chunk text, table headers and cells."""
    return ([c["text"] for c in chunks]
            + [col for t in tables for col in t["columns"]]
            + [cell for t in tables for row in t["rows"] for cell in row["cells"]])
