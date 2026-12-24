"""Printed page detection from word boxes, using layouts seen in real reports.

Page is 612 x 792pt (portrait) unless noted; footer band is the bottom 10% (y > 712.8).
"""
import json

from ingest import pages
from ingest.pages import cached_printed_pages, citation_label, pdf_link, printed_page_from_words

H = 792


def words(*items):
    """items: (text, x0, top). Width and bottom are not used beyond a sane default."""
    return [{"text": t, "x0": x, "x1": x + 20, "top": top, "bottom": top + 8} for t, x, top in items]


FOOTER_TEXT = [("Infosys", 422), ("Integrated", 447), ("Annual", 484), ("Report", 509), ("2023-24", 534)]


def test_number_on_left_of_footer():
    page = words(("288", 45, 760), *[(t, x, 760) for t, x in FOOTER_TEXT])
    assert printed_page_from_words(page, H) == "288"


def test_number_on_right_of_footer_ignores_year():
    page = words(("Infosys", 51, 760), ("Annual", 112, 760), ("Report", 138, 760),
                 ("2023-24", 163, 760), ("289", 554, 760))
    assert printed_page_from_words(page, H) == "289"


def test_two_page_spread_gives_range():
    # Landscape spread (1224 wide): left page number at far left, right page at far right.
    page = words(("42", 45, 760), ("Infosys", 300, 760), ("Integrated", 340, 760),
                 ("Annual", 400, 760), ("Report", 440, 760), ("2023-24", 480, 760),
                 ("43", 1160, 760))
    assert printed_page_from_words(page, H) == "42-43"


def test_page_without_number_is_none():
    # Index page: body text only, nothing in the header or footer bands.
    page = words(("Index", 50, 60 + 40), ("Consolidated", 50, 300), ("Balance", 120, 300))
    assert printed_page_from_words(page, H) is None
    # Footer present but carries no number.
    page = words(*[(t, x, 760) for t, x in FOOTER_TEXT])
    assert printed_page_from_words(page, H) is None


def test_table_row_above_footer_is_not_a_page_number():
    # Real case (Infosys FY24, PDF page 41): currency rows ending in "49" sit inside the
    # footer band, above the footer line. Only the outermost line counts.
    page = words(("In", 68, 725), ("Chinese", 77, 725), ("Yuan", 107, 725), ("43", 385, 725),
                 ("49", 555, 725),
                 *[(t, x - 371, 760) for t, x in FOOTER_TEXT], ("327", 554, 760))
    assert printed_page_from_words(page, H) == "327"


def test_table_row_as_last_line_gives_none():
    # Real case (Infosys FY24, PDF page 15): landscape table runs to the bottom, the printed
    # number is rotated in the side margin. The last line ends in "35" but is a table row.
    page = words(("(Refer", 53, 584), ("to", 70, 584), ("Note", 77, 584), ("1", 136, 584),
                 ("–", 166, 584), ("34", 240, 584), ("–", 278, 584), ("–", 691, 584),
                 ("35", 721, 584))
    assert printed_page_from_words(page, 612) is None


def test_non_consecutive_numbers_on_one_line_are_ambiguous():
    page = words(("12", 45, 760), ("Notes", 300, 760), ("40", 554, 760))
    assert printed_page_from_words(page, H) is None


def test_year_alone_is_not_a_page_number():
    page = words(("April", 51, 760), ("18,", 70, 760), ("2024", 82, 760))
    assert printed_page_from_words(page, H) is None


def test_number_in_header_when_footer_empty():
    page = words(("Directors'", 51, 30), ("Report", 110, 30), ("57", 554, 30))
    assert printed_page_from_words(page, H) == "57"


def test_citation_prefers_printed_page():
    assert citation_label("Infosys", "FY24", "288", 2) == "Infosys FY24, p. 288"
    assert citation_label("Infosys", "FY24", "42-43", 30) == "Infosys FY24, pp. 42-43"
    assert citation_label("Infosys", "FY24", None, 1) == "Infosys FY24, PDF p. 1"
    assert pdf_link("infosys_FY24.pdf", 2) == "infosys_FY24.pdf#page=2"


def test_printed_page_map_is_cached_until_pdf_or_detector_changes(tmp_path, monkeypatch):
    pdf = tmp_path / "tcs_FY25.pdf"
    pdf.write_bytes(b"%PDF first copy")
    cache = tmp_path / "cache" / "printed_pages.json"
    calls = []

    def detect(path):
        calls.append(path)
        return {1: None, 2: "2-3", 3: "4"}

    first = cached_printed_pages(pdf, cache, detect)
    assert first == {1: None, 2: "2-3", 3: "4"} and len(calls) == 1
    assert json.loads(cache.read_text())["pages"] == {"1": None, "2": "2-3", "3": "4"}

    # Same file: read from the cache, int keys restored, detector not run.
    assert cached_printed_pages(pdf, cache, detect) == first and len(calls) == 1

    # Same name, different content (a replaced PDF): detected again.
    pdf.write_bytes(b"%PDF exchange copy")
    cached_printed_pages(pdf, cache, detect)
    assert len(calls) == 2

    # Detection rule changed: detected again.
    monkeypatch.setattr(pages, "DETECTOR_VERSION", pages.DETECTOR_VERSION + 1)
    cached_printed_pages(pdf, cache, detect)
    assert len(calls) == 3
