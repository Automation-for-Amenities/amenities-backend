"""Unit tests for CUPS option mapping (no cupsd required)."""
from app.infrastructure.printing.cups_backend import settings_to_cups_options, _parse_lp_job_id


def test_settings_to_cups_options_core():
    opts = settings_to_cups_options({
        "copies": 2,
        "colour_mode": "bw",
        "sides": "double_long_edge",
        "paper_size": "A4",
        "orientation": "portrait",
        "page_range": "1-3,5",
        "pages_per_sheet": 2,
        "finishing": "staple",
    })
    assert opts["copies"] == "2"
    assert opts["print-color-mode"] == "monochrome"
    assert opts["sides"] == "two-sided-long-edge"
    assert opts["media"] == "A4"
    assert opts["orientation-requested"] == "3"
    assert opts["page-ranges"] == "1-3,5"
    assert opts["number-up"] == "2"
    assert opts["finishings"] == "4"


def test_colour_and_single_sided():
    opts = settings_to_cups_options({"colour_mode": "colour", "sides": "single"})
    assert opts["print-color-mode"] == "color"
    assert opts["sides"] == "one-sided"


def test_parse_lp_job_id():
    assert _parse_lp_job_id("request id is Front_Desk-42 (1 file(s))\n") == "Front_Desk-42"
    assert _parse_lp_job_id("nothing useful") is None
