import json
from pathlib import Path

import pytest

from ingest.quality import FLAG_SHARE, report_texts, text_quality

ROOT = Path(__file__).resolve().parent.parent
# Real outputs, gitignored: these tests skip on a fresh clone.
OLD_TCS_FY25 = ROOT / "data" / "samples" / "processed" / "TCS_FY25_original.json"
CLEAN_REPORT = ROOT / "data" / "processed" / "Infosys_FY24.json"


def quality_of(path: Path) -> dict:
    record = json.loads(path.read_text(encoding="utf-8"))
    return text_quality(report_texts(record["chunks"], record["tables"]))


@pytest.mark.skipif(not OLD_TCS_FY25.exists(), reason="old TCS FY25 output not present")
def test_old_tcs_fy25_copy_is_flagged():
    q = quality_of(OLD_TCS_FY25)
    assert q["flagged"], q  # measured 0.68%: digits came out as Calibri glyph numbers


@pytest.mark.skipif(not CLEAN_REPORT.exists(), reason="processed Infosys FY24 not present")
def test_clean_report_is_not_flagged():
    q = quality_of(CLEAN_REPORT)
    assert not q["flagged"], q


def test_threshold_sits_between_measured_clean_and_broken_reports():
    # Same counts as measured on the real files, so this holds without them.
    assert not text_quality(["x" * 1_774_439 + "\uf06c" * 82])["flagged"]   # Wipro FY24, 0.005%
    assert text_quality(["x" * 1_377_186 + "ϰ" * 9_439])["flagged"]         # old TCS FY25, 0.68%
    assert FLAG_SHARE == 0.001


def test_clean_text_is_not_flagged():
    q = text_quality(["Revenue from operations 2,55,324 (In ₹ crore) – 12.5%", "• Attrition 13.3%"])
    assert q["suspicious_chars"] == 0 and not q["flagged"]


def test_glyph_debris_is_counted_and_flagged():
    # Real cells from the first TCS FY25 copy: digits came out as Calibri glyph numbers.
    texts = ["2,55,32ϰ", "FY 2Ϭ2ϱ", "1(cid:1004)2"]
    q = text_quality(texts)
    assert q["suspicious_chars"] == 4  # ϰ, Ϭ, ϱ and one (cid:N)
    assert q["flagged"]
    assert not text_quality(texts, flag_share=0.5)["flagged"]


def test_report_texts_covers_chunks_headers_and_cells():
    chunks = [{"text": "chunk"}]
    tables = [{"columns": ["Particulars", "FY25"], "rows": [{"cells": ["Revenue", "100"]}]}]
    assert report_texts(chunks, tables) == ["chunk", "Particulars", "FY25", "Revenue", "100"]
