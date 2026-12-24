"""Tests docling_to_elements on a DoclingDocument built in code (no PDF, no models)."""
from docling_core.types.doc import (BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument,
                                    ProvenanceItem, Size, TableCell, TableData)

from ingest.parse_pdf import docling_to_elements, looks_like_heading


def prov(page):
    return ProvenanceItem(page_no=page, bbox=BoundingBox(l=0, t=0, r=10, b=10), charspan=(0, 1))


def cell(text, r, c, header=False):
    return TableCell(text=text, start_row_offset_idx=r, end_row_offset_idx=r + 1,
                     start_col_offset_idx=c, end_col_offset_idx=c + 1, column_header=header)


def build_doc():
    doc = DoclingDocument(name="sample")
    for p in (1, 2):
        doc.add_page(page_no=p, size=Size(width=600, height=800))
    doc.add_text(DocItemLabel.PAGE_HEADER, "Annual Report 2023-24", prov=prov(1))
    doc.add_heading("Directors' Report", prov=prov(1))
    doc.add_text(DocItemLabel.TEXT, "Revenue grew  8%\nyear on year.", prov=prov(1))
    doc.add_heading("12,345", prov=prov(1))  # bold number mislabelled as a heading
    data = TableData(num_rows=2, num_cols=2, table_cells=[
        cell("Particulars", 0, 0, True), cell("FY24", 0, 1, True),
        cell("Revenue", 1, 0), cell("100", 1, 1)])
    doc.add_table(data=data, prov=prov(2))
    doc.add_text(DocItemLabel.FOOTNOTE, "* Restated.", prov=prov(2))
    return doc


def test_docling_to_elements():
    elements = docling_to_elements(build_doc())
    assert [e["kind"] for e in elements] == ["heading", "text", "text", "table", "text", "page_header"]
    assert elements[-1] == {"kind": "page_header", "page": 1, "text": "Annual Report 2023-24"}
    assert elements[0] == {"kind": "heading", "page": 1, "text": "Directors' Report", "top": 0.0}
    assert elements[1]["text"] == "Revenue grew 8% year on year."
    assert elements[2]["text"] == "12,345"  # demoted to text
    table = elements[3]
    assert table["page"] == 2 and table["header_rows"] == 1
    assert table["grid"] == [["Particulars", "FY24"], ["Revenue", "100"]]
    assert elements[4]["label"] == "footnote"


def test_text_inside_pictures_is_kept_and_never_a_heading():
    # TCS FY25 p.14: the CEO letter's signature is a caption under the signature image
    doc = DoclingDocument(name="sample")
    doc.add_page(page_no=14, size=Size(width=600, height=800))
    doc.add_heading("Dear Shareholders,", prov=prov(14))
    doc.add_text(DocItemLabel.TEXT, "We thank you for your continued support.", prov=prov(14))
    picture = doc.add_picture(prov=prov(14))
    doc.add_text(DocItemLabel.CAPTION, "Best regards, K Krithivasan Chief Executive Officer and Managing Director",
                 prov=prov(14), parent=picture)
    doc.add_heading("Performance highlights", prov=prov(14), parent=picture)  # a graphic's title
    doc.add_text(DocItemLabel.PAGE_FOOTER, "Integrated Annual Report 2024-25", prov=prov(14), parent=picture)
    elements = docling_to_elements(doc)
    assert [(e["kind"], e["text"][:20]) for e in elements] == [
        ("heading", "Dear Shareholders,"), ("text", "We thank you for you"),
        ("text", "Best regards, K Krit"), ("text", "Performance highligh")]
    assert elements[2]["label"] == "caption"


def test_heading_top_from_bottom_left_box():
    # PDFs measure from the bottom-left corner: a box whose top edge is at y=720 on an
    # 800-high page starts 10% down from the top.
    doc = DoclingDocument(name="sample")
    doc.add_page(page_no=1, size=Size(width=600, height=800))
    box = BoundingBox(l=0, t=720, r=100, b=700, coord_origin=CoordOrigin.BOTTOMLEFT)
    doc.add_heading("Notes to the Consolidated Financial Statements",
                    prov=ProvenanceItem(page_no=1, bbox=box, charspan=(0, 1)))
    assert docling_to_elements(doc)[0]["top"] == 0.1


def test_looks_like_heading():
    assert looks_like_heading("Risk Factors")
    assert not looks_like_heading("2,40,893")
    assert not looks_like_heading("A" * 200)
