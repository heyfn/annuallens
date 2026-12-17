from ingest.chunker import (NO_SECTION, build_chunks, find_document_parts, headers_match,
                            merge_short_chunks, split_long, strip_contd)

LONG = "This sentence is long enough to stand as a chunk on its own in the tests here. " * 2


def make(elements, printed_pages=None, min_chars=0):
    return build_chunks(elements, company="Wipro", fiscal_year="FY24",
                        printed_pages=printed_pages, max_chars=200, min_chars=min_chars)


def table(page, grid=None):
    return {"kind": "table", "page": page, "header_rows": 1, "caption": "",
            "grid": grid or [["Particulars", "FY24"], ["Total assets", "1,000"]]}


def test_chunks_follow_headings_and_pages():
    chunks, tables = make([
        {"kind": "text", "page": 1, "text": "Intro text."},
        {"kind": "heading", "page": 2, "text": "Risk Management"},
        {"kind": "text", "page": 2, "text": "Currency risk."},
        {"kind": "text", "page": 2, "text": "Client concentration."},
        {"kind": "text", "page": 3, "text": "Cyber risk."},
    ], printed_pages={1: None, 2: "42-43", 3: "44"})
    assert [(c["section"], c["pdf_page"], c["printed_page"], c["text"]) for c in chunks] == [
        (NO_SECTION, 1, None, "Intro text."),
        ("Risk Management", 2, "42-43", "Currency risk. Client concentration."),
        ("Risk Management", 3, "44", "Cyber risk."),
    ]
    assert chunks[1]["section_category"] == "Risk factors"
    assert all(c["type"] == "text" and c["company"] == "Wipro" for c in chunks)
    assert [c["id"] for c in chunks] == ["Wipro_FY24_00000", "Wipro_FY24_00001", "Wipro_FY24_00002"]
    assert tables == []


def test_long_text_is_split_under_limit():
    sentence = "Attrition fell this year across all units. "
    chunks, _ = make([{"kind": "text", "page": 5, "text": sentence * 20}])
    assert len(chunks) > 1
    assert all(len(c["text"]) <= 200 and c["pdf_page"] == 5 for c in chunks)
    assert all(c["printed_page"] is None for c in chunks)  # no page map given


def test_split_long_handles_one_huge_word_run():
    pieces = split_long("x" * 250, 100)
    assert [len(p) for p in pieces] == [100, 100, 50]


def test_table_becomes_record_and_summary_chunk():
    chunks, tables = make([{"kind": "heading", "page": 9, "text": "Balance Sheet"}, table(9)],
                          printed_pages={9: "297"})
    assert len(tables) == 1
    assert tables[0]["rows"] == [{"cells": ["Total assets", "1,000"], "is_total_candidate": False}]
    assert tables[0]["section"] == "Balance Sheet"
    assert (tables[0]["pdf_page"], tables[0]["printed_page"]) == (9, "297")
    assert (chunks[0]["pdf_page"], chunks[0]["printed_page"]) == (9, "297")
    assert chunks[0]["type"] == "table" and chunks[0]["table_id"] == tables[0]["id"]
    assert "page 297" in chunks[0]["text"] and "Total assets | 1,000" in chunks[0]["text"]


def test_strip_contd():
    assert strip_contd("Consolidated Balance Sheet (contd.)") == "Consolidated Balance Sheet"
    assert strip_contd("2.12 Equity - Continued") == "2.12 Equity"
    assert strip_contd("Notes (Cont'd)") == "Notes"
    assert strip_contd("Accounting policy") == "Accounting policy"


def test_running_header_is_document_part_not_section():
    part = "Consolidated Financial Statements"
    elements = []
    for page in range(1, 6):
        elements += [{"kind": "heading", "page": page, "text": part},
                     {"kind": "text", "page": page, "text": LONG}]
    elements.insert(3, {"kind": "heading", "page": 2, "text": "2.5 Investments"})
    chunks, _ = make(elements)
    assert all(c["document_part"] == part for c in chunks)
    assert all(c["section"] != part for c in chunks)
    # The real heading on page 2 survives the running header that opens pages 3 to 5.
    assert [c["section"] for c in chunks] == [NO_SECTION] + ["2.5 Investments"] * 4


def test_page_header_element_sets_document_part_and_carries_forward():
    running, parts = find_document_parts([
        {"kind": "page_header", "page": 1, "text": "Board's Report"},
        {"kind": "text", "page": 2, "text": LONG},
        {"kind": "page_header", "page": 3, "text": "Integrated Annual Report 2023-24"},
        {"kind": "page_header", "page": 3, "text": "Corporate Governance (contd.)"},
        {"kind": "page_header", "page": 3, "text": "302"},  # rotated page number on a landscape page
    ])
    assert running == {"Board's Report", "Corporate Governance"}
    assert parts == {1: "Board's Report", 2: "Board's Report", 3: "Corporate Governance"}


def test_contd_heading_keeps_section_and_links_continued_table():
    chunks, tables = make([
        {"kind": "heading", "page": 4, "text": "Consolidated Balance Sheet"},
        table(4),
        {"kind": "heading", "page": 5, "text": "Consolidated Balance Sheet (contd.)"},
        {"kind": "text", "page": 5, "text": "(₹ in crore)"},
        table(5),
        {"kind": "heading", "page": 6, "text": "2.1 Property"},
        table(6),
    ], min_chars=100)
    assert [t["section"] for t in tables] == ["Consolidated Balance Sheet"] * 2 + ["2.1 Property"]
    assert tables[0]["continues_table_id"] is None
    assert tables[1]["continues_table_id"] == tables[0]["id"]
    assert tables[2]["continues_table_id"] is None  # new section, not a continuation
    # The unit line was merged into the table chunk that follows it on page 5.
    page5 = [c for c in chunks if c["pdf_page"] == 5]
    assert len(page5) == 1 and page5[0]["text"].startswith("(₹ in crore)\nTable from")
    assert page5[0]["continues_table_id"] == tables[0]["id"]


def test_table_with_different_columns_is_not_a_continuation():
    _, tables = make([table(4), table(5, [["A", "B", "C"], ["x", "1", "2"]])])
    assert tables[1]["continues_table_id"] is None


def test_same_width_but_different_headers_without_contd_is_not_linked():
    # Real case (Infosys FY24, T0029 -> T0030): a carrying-value table followed on the next
    # page by a useful-life table with the same number of columns.
    _, tables = make([
        {"kind": "heading", "page": 29, "text": "2.2 Property, plant and equipment"},
        table(29, [["Particulars", "Buildings"], ["Carrying value as at March 31, 2024", "7,248"]]),
        table(30, [["Asset class", "Estimated useful life (in years)"], ["Buildings", "22-25"]]),
    ])
    assert tables[1]["continues_table_id"] is None


def test_identical_headers_link_without_contd():
    _, tables = make([table(69, [["Name", "Country"], ["Infosys Consulting AG", "Switzerland"]]),
                      table(70, [["Name", "Country"], ["Infosys Consulting GmbH", "Germany"]])])
    assert tables[1]["continues_table_id"] == tables[0]["id"]


def test_headers_match_tolerates_docling_variations():
    # All from Infosys FY24 continued tables.
    assert headers_match(["Particulars", "Vehicles", "(In ₹ crore) Total"], ["Particulars", "Vehicles", "Total"])
    assert headers_match(["Particulars", "As at March 2024", "31, 2023"],
                         ["Particulars", "As at March 31, / 2024", "As at March 31, / 2023"])
    assert headers_match(["Name of entity", "Net assets"], ["Name of entity", "Net assets / Amount (In ₹ crore)"])
    # Different tables of the same width.
    assert not headers_match(["Particulars", "Amount in CWIP for a period"], ["Particulars", "To be completed in"])
    assert not headers_match(["Segment", "As at March 31, 2024"], ["Particulars", "As at March 31, 2024"])
    assert not headers_match(["Particulars", "col_2"], ["Particulars", "Reserves and surplus"])
    assert not headers_match(["Particulars", "(In ₹ crore)"], ["Particulars", "Gratuity"])


def test_signature_block_is_dropped():
    chunks, tables = make([table(14, [
        ["for Deloitte Haskins & Sells LLP Firm's Registration No: 117366W",
         "for and on behalf of the Board of Directors of Infosys Limited"],
        ["Sanjiv V. Pilgaonkar Partner Membership No. 039826", "D. Sundaram Director DIN: 00016304"],
        ["Bengaluru April 18, 2024", "Jayesh Sanghrajka Chief Financial Officer"]])])
    assert chunks == [] and tables == []


def test_merge_short_chunks():
    def c(page, text, kind="text"):
        return {"pdf_page": page, "type": kind, "text": text}
    merged = merge_short_chunks([c(1, "Short."), c(1, "Also short."), c(1, LONG),
                                 c(2, "Tail on page 2."), c(3, LONG)], min_chars=100)
    assert [m["text"] for m in merged] == [f"Short.\nAlso short.\n{LONG}", "Tail on page 2.", LONG]
