import pytest

from ingest.metadata import parse_filename, section_category


@pytest.mark.parametrize("name, expected", [
    ("tcs_FY24.pdf", ("TCS", "FY24")),
    ("Infosys-fy2025.pdf", ("Infosys", "FY25")),
    ("hdfc-bank_FY22.pdf", ("HDFC Bank", "FY22")),
    ("data/raw/wipro FY23.pdf", ("Wipro", "FY23")),
])
def test_parse_filename(name, expected):
    assert parse_filename(name) == expected


def test_parse_filename_rejects_unknown_company():
    with pytest.raises(ValueError):
        parse_filename("reliance_FY24.pdf")


def test_parse_filename_requires_year():
    with pytest.raises(ValueError):
        parse_filename("tcs_annual_report.pdf")


def test_section_category():
    assert section_category("Standalone Balance Sheet as at March 31, 2024") == "Balance sheet"
    assert section_category("Risk Management Framework") == "Risk factors"
    assert section_category("Our journey") == "Other"
