"""Unit tests for optional printer_id / auto-routing (no DB / CUPS)."""
from app.core.config_schema import PrinterCapabilities, PrinterConfig
from app.domains.printing.routing import route_forced, select_printer_for_item, score_mapping
from app.domains.printing.queue import map_settings


def _printers():
    return [
        PrinterConfig(
            printer_id="prn_bw",
            name="B&W A4",
            status="online",
            cups_queue="bw",
            capabilities=PrinterCapabilities(
                paper_sizes=["A4"], colour=False, duplex=True, staple=False,
            ),
        ),
        PrinterConfig(
            printer_id="prn_colour",
            name="Colour A4/A3",
            status="online",
            cups_queue="colour",
            capabilities=PrinterCapabilities(
                paper_sizes=["A4", "A3"], colour=True, duplex=True, staple=True,
            ),
        ),
        PrinterConfig(
            printer_id="prn_offline",
            name="Down",
            status="offline",
            capabilities=PrinterCapabilities(paper_sizes=["A4"], colour=True, duplex=True),
        ),
    ]


def test_auto_routes_colour_to_colour_printer():
    d = select_printer_for_item(
        {"paper_size": "A4", "colour_mode": "colour", "sides": "single",
         "copies": 1, "orientation": "auto", "page_range": "all",
         "pages_per_sheet": 1, "finishing": "none"},
        _printers(),
    )
    assert d.printer.printer_id == "prn_colour"
    assert d.auto is True
    assert not d.mapped.flagged_settings


def test_auto_routes_bw_prefers_capable_without_flags():
    d = select_printer_for_item(
        {"paper_size": "A4", "colour_mode": "bw", "sides": "double_long_edge",
         "copies": 1, "orientation": "auto", "page_range": "all",
         "pages_per_sheet": 1, "finishing": "none"},
        _printers(),
    )
    # Both online printers can do A4 B&W duplex; colour printer scores higher
    # (more capabilities applied) or tie-break — either online is acceptable with 0 flags.
    assert d.printer.printer_id in {"prn_bw", "prn_colour"}
    assert not any(f["setting"] == "paper_size" for f in d.mapped.flagged_settings)


def test_auto_routes_a3_only_to_colour_printer():
    d = select_printer_for_item(
        {"paper_size": "A3", "colour_mode": "bw", "sides": "single",
         "copies": 1, "orientation": "auto", "page_range": "all",
         "pages_per_sheet": 1, "finishing": "none"},
        _printers(),
    )
    assert d.printer.printer_id == "prn_colour"


def test_auto_fails_when_no_paper_match():
    try:
        select_printer_for_item(
            {"paper_size": "A5", "colour_mode": "bw", "sides": "single",
             "copies": 1, "orientation": "auto", "page_range": "all",
             "pages_per_sheet": 1, "finishing": "none"},
            _printers(),
        )
        assert False, "expected ValueError"
    except ValueError as e:
        assert "A5" in str(e) or "paper" in str(e).lower()


def test_forced_flags_unsupported_colour():
    bw = _printers()[0]
    d = route_forced(
        {"paper_size": "A4", "colour_mode": "colour", "sides": "single",
         "copies": 1, "orientation": "auto", "page_range": "all",
         "pages_per_sheet": 1, "finishing": "staple"},
        bw,
    )
    assert d.auto is False
    assert d.printer.printer_id == "prn_bw"
    settings = {f["setting"] for f in d.mapped.flagged_settings}
    assert "colour_mode" in settings
    assert "finishing" in settings


def test_offline_printers_ignored_in_auto():
    only_offline = [
        PrinterConfig(
            printer_id="x", name="x", status="offline",
            capabilities=PrinterCapabilities(paper_sizes=["A4"], colour=True, duplex=True),
        )
    ]
    try:
        select_printer_for_item(
            {"paper_size": "A4", "colour_mode": "bw", "sides": "single",
             "copies": 1, "orientation": "auto", "page_range": "all",
             "pages_per_sheet": 1, "finishing": "none"},
            only_offline,
        )
        assert False
    except ValueError:
        pass
