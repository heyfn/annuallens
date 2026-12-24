import pytest

from retrieval.documents import (canonical_units, fiscal_years, report_documents,
                                 report_default_units, table_units)


@pytest.mark.parametrize("text, expected", [
    ("(In ₹ crore)", "INR crore"),
    ("(` crore)", "INR crore"),                                                   # TCS rupee glyph
    ("(C in millions, except share and per share data, unless otherwise stated)", "INR million"),
    ("(H in millions)", "INR million"),                                           # Wipro glyphs:
    ("As at March 31, 2025 / I Million", "INR million"),                          # H, I, K, C
    ("(Figures in H million except otherwise stated)", "INR million"),
    ("Convenience translation into U.S. Dollar in millions (unaudited)", "USD million"),
    ("Convenience translation into US dollar in millions (unaudited)", "USD million"),
    ("(in US$ million)", "USD million"),
    ("(in millions)", "million"),                                                 # no currency: say so
    ("Number of basic shares in millions", "million"),                            # 'c' is not a rupee
    ("Particulars", None),
])
def test_canonical_units(text, expected):
    assert canonical_units(text) == expected


@pytest.mark.parametrize("headers, expected", [
    (["Particulars", "Year ended March 31, 2025", "Year ended March 31, 2024"], ["FY25", "FY24"]),
    (["Particulars", "2024-25", "2023-24"], ["FY25", "FY24"]),
    (["Particulars", "FY2023-24"], ["FY24"]),
    (["FY 2025 / No. of employees", "FY 2024*"], ["FY25", "FY24"]),
    (["As at March 31, / 2025", "As at March 31, / 2024"], ["FY25", "FY24"]),
    (["Quarter ended December 31, 2024"], ["FY25"]),  # Dec 2024 is in FY25 (April-March)
    (["Particulars", "Note", "2,40,893"], []),        # an amount is not a year
])
def test_fiscal_years(headers, expected):
    assert fiscal_years(headers) == expected


def record():
    def table(tid, columns, units="", rows=(("Revenue from operations", "2,55,324", "2,40,893"),)):
        return {"id": tid, "caption": "", "units": units, "columns": columns,
                "rows": [{"cells": list(r), "is_total_candidate": False} for r in rows]}
    tables = [table("T1", ["col_0", "Year ended March 31, 2025", "(` crore) Year ended March 31, 2024"]),
              table("T2", ["Particulars", "2025", "2024"], units="(In ₹ crore)"),
              table("T3", ["Particulars", "2025", "2024"])]
    base = {"company": "TCS", "fiscal_year": "FY25", "pdf_page": 182, "printed_page": "179",
            "document_part": "Consolidated Financial Statements 2024-25",
            "section": "Consolidated Statement of Profit and Loss"}
    chunks = [{**base, "id": "c1", "type": "table", "table_id": "T1", "text": "summary"},
              {**base, "id": "c2", "type": "table", "table_id": "T3", "text": "summary"},
              {**base, "id": "c3", "type": "text", "text": "Revenue grew 6%.", "document_part": None,
               "printed_page": None}]
    return {"source_file": "tcs_FY25.pdf", "chunks": chunks, "tables": tables}


def test_table_document_carries_context_units_years_and_rows():
    docs = {d["id"]: d for d in report_documents(record())}
    text = docs["c1"]["text"]
    lines = text.split("\n")
    assert lines[0] == ("TCS FY25 annual report | Consolidated Financial Statements 2024-25 | "
                        "Section: Consolidated Statement of Profit and Loss")
    assert "Units: INR crore" in lines
    assert "Years: FY25, FY24" in lines
    assert "Revenue from operations | 2,55,324 | 2,40,893" in lines


def test_table_without_units_says_so_and_gives_report_default():
    docs = {d["id"]: d for d in report_documents(record())}
    assert "Units: not stated on the table (report mostly uses INR crore)" in docs["c2"]["text"]


def test_text_document_gets_header_and_metadata_has_no_none():
    docs = {d["id"]: d for d in report_documents(record())}
    assert docs["c3"]["text"] == "TCS FY25 annual report | Section: Consolidated Statement of Profit and Loss\nRevenue grew 6%."
    for d in docs.values():
        assert all(v is not None for v in d["metadata"].values())
    assert docs["c3"]["metadata"]["printed_page"] == "" and docs["c1"]["metadata"]["pdf_page"] == 182


def test_report_default_units():
    tables = record()["tables"]
    assert table_units(tables[2]) is None
    assert report_default_units(tables) == "INR crore"
