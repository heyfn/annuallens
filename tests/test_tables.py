import pytest

from ingest.tables import (MAX_SUMMARY_ROWS, YEAR_CELL, grid_to_table, is_total_candidate,
                           join_number, summarize_table)


def cells(rows):
    return [r["cells"] for r in rows]


def test_grid_to_table_single_header():
    grid = [["Particulars", "FY24", "FY23"],
            ["Revenue", "2,40,893", "2,25,458"],
            ["", "", ""],
            ["Net profit", " 45,908 ", "42,147"]]
    columns, rows, units = grid_to_table(grid)
    assert columns == ["Particulars", "FY24", "FY23"]
    assert cells(rows) == [["Revenue", "2,40,893", "2,25,458"], ["Net profit", "45,908", "42,147"]]
    assert units == ""


def test_grid_to_table_two_header_rows_and_ragged_rows():
    grid = [["", "Consolidated", "Consolidated"],
            ["Particulars", "FY24", "FY23"],
            ["Revenue", "100"]]
    columns, rows, _ = grid_to_table(grid, header_rows=2)
    assert columns == ["Particulars", "Consolidated / FY24", "Consolidated / FY23"]
    assert cells(rows) == [["Revenue", "100", ""]]


def test_year_row_below_header_joins_header():
    # Real layout (Infosys FY24, printed p. 300): Docling marks only the first row as header.
    grid = [["Particulars", "Note", "Year ended March 31,", "Year ended March 31,"],
            ["", "", "2024", "2023"],
            ["Owners of the Company", "", "26,233", "24,095"],
            ["", "", "26,248", "24,108"]]
    columns, rows, _ = grid_to_table(grid)
    assert columns == ["Particulars", "Note", "Year ended March 31, / 2024",
                       "Year ended March 31, / 2023"]
    assert [r["is_total_candidate"] for r in rows] == [False, True]


def test_unit_row_marked_as_header_is_lifted_out():
    # Real layout (Infosys FY24, T0026): Docling marks only "(In ₹ crore)" as the header.
    grid = [["", "(In ₹ crore)", "(In ₹ crore)"],
            ["Particulars", "As at March 31,", "As at March 31,"],
            ["", "2024", "2023"],
            ["Carrying value at the beginning", "7,248", "6,195"]]
    columns, rows, units = grid_to_table(grid, header_rows=1)
    assert units == "(In ₹ crore)"
    assert columns == ["Particulars", "As at March 31, / 2024", "As at March 31, / 2023"]
    assert cells(rows) == [["Carrying value at the beginning", "7,248", "6,195"]]


def test_unit_fragment_and_header_without_amounts():
    # Real layout (T0004): the unit line was split, leaving "(In" in the header cells.
    grid = [["", "", "(In", "(In"],
            ["Particulars", "Note", "As at March 31,", "As at March 31,"],
            ["", "", "2024", "2023"],
            ["Assets", "", "", ""]]
    columns, rows, units = grid_to_table(grid)
    assert units == "(In"
    assert columns[2:] == ["As at March 31, / 2024", "As at March 31, / 2023"]


def test_rows_repeating_first_header_cell_join_header():
    # Real layout (T0013, statement of changes in equity): multi-row header, each row
    # starting with "Particulars".
    grid = [["Particulars", "Other equity", "Other equity"],
            ["Particulars", "Reserves and surplus", "Reserves and surplus"],
            ["Particulars", "Capital reserve", "Retained earnings"],
            ["Balance as at April 1, 2023", "54", "81,165"],
            ["Particulars", "Note", "x"]]  # later rows are data even if they repeat the label
    columns, rows, _ = grid_to_table(grid)
    assert columns == ["Particulars", "Other equity / Reserves and surplus / Capital reserve",
                       "Other equity / Reserves and surplus / Retained earnings"]
    assert len(rows) == 2


def test_no_header_when_first_row_after_units_has_amounts():
    columns, rows, units = grid_to_table([["(₹ in crore)"], ["Revenue", "100"]])
    assert units == "(₹ in crore)" and columns == ["col_0", "col_1"]
    assert cells(rows) == [["Revenue", "100"]]


@pytest.mark.parametrize("cell", ["2024", "2023-24", "2023–2024", "FY24", "FY 2024", "fy2023-24",
                                  "Fiscal 2024", "As at March 31, 2024", "March 31, 2023"])
def test_year_cells(cell):
    assert YEAR_CELL.fullmatch(cell)


@pytest.mark.parametrize("cell", ["24", "26,248", "Note", "2.12", "Revenue 2024"])
def test_not_year_cells(cell):
    assert not YEAR_CELL.fullmatch(cell)


def test_total_candidates():
    assert is_total_candidate(["", "", "26,248", "(7)"])
    assert is_total_candidate(["", "-", "1,76,990"])
    assert not is_total_candidate(["Total grants", "41,87,902"])     # labelled
    assert not is_total_candidate(["", "-", "–"])                   # nil row, no amount
    assert not is_total_candidate(["", "Equity-settled RSUs", "5"])  # text in a cell
    assert not is_total_candidate(["", "2024", "2023"])              # mid-table year row


@pytest.mark.parametrize("raw, expected", [
    ("2, 59, 286", "2,59,286"),        # TCS FY25 P&L, total income
    ("26 . 5", "26.5"),
    ("(3, 557)", "(3,557)"),
    ("12. 5%", "12.5%"),
    ("Notes 3, 4", "Notes 3, 4"),      # text: left alone
    ("58 2", "58 2"),                  # no separator: two numbers or one? kept
    ("2,40,893", "2,40,893"),
])
def test_join_number(raw, expected):
    assert join_number(raw) == expected


def test_grid_cells_have_number_gaps_removed():
    _, rows, _ = grid_to_table([["Particulars", "FY25"], ["TOTAL INCOME", "2, 59, 286"]])
    assert cells(rows) == [["TOTAL INCOME", "2,59,286"]]


def test_grid_to_table_empty():
    assert grid_to_table([["", None]]) == ([], [], "")


def test_summary_mentions_context_and_all_row_labels():
    rows = [{"cells": [f"Item {i}", str(i)], "is_total_candidate": False}
            for i in range(MAX_SUMMARY_ROWS + 3)]
    text = summarize_table(["Particulars", "FY24"], rows, company="TCS", fiscal_year="FY24",
                           section="Balance sheet", pdf_page=12, printed_page="212",
                           caption="Standalone")
    assert "TCS FY24" in text and "page 212" in text and "Caption: Standalone" in text
    assert f"Item {MAX_SUMMARY_ROWS + 2}" in text  # labels past the cap are still listed


def test_summary_falls_back_to_pdf_page():
    text = summarize_table(["A"], [{"cells": ["x"], "is_total_candidate": False}],
                           company="TCS", fiscal_year="FY24",
                           section="Other", pdf_page=12, printed_page=None)
    assert "PDF page 12" in text
