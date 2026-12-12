from app.core.config_schema import PrinterCapabilities, PrinterConfig
from app.domains.printing.queue import map_settings
from app.shared.print_settings import PrintSettings


def printer(*, paper_sizes=None, colour=True, duplex=True, staple=False):
    return PrinterConfig(
        printer_id="test-printer",
        name="Test printer",
        capabilities=PrinterCapabilities(
            paper_sizes=paper_sizes or ["A4"],
            colour=colour,
            duplex=duplex,
            staple=staple,
        ),
    )


def test_map_settings_applies_supported_options():
    settings = PrintSettings().model_dump(mode="json")

    mapped = map_settings(settings, printer())

    assert mapped.flagged_settings == []
    assert mapped.applied_settings == [
        "paper_size", "colour_mode", "sides", "copies", "orientation",
        "page_range", "pages_per_sheet", "finishing",
    ]
    assert mapped.ticket["settings"]["paper_size"] == "A4"
    assert mapped.ticket["printer_id"] == "test-printer"


def test_map_settings_flags_unsupported_printer_capabilities():
    settings = PrintSettings(
        paper_size="A3", colour_mode="colour", sides="double_long_edge",
        finishing="staple",
    ).model_dump(mode="json")

    mapped = map_settings(
        settings,
        printer(paper_sizes=["A4"], colour=False, duplex=False, staple=False),
    )

    assert {item["setting"] for item in mapped.flagged_settings} == {
        "paper_size", "colour_mode", "sides", "finishing",
    }
    assert "paper_size" not in mapped.ticket["settings"]
    assert "copies" in mapped.ticket["settings"]
    assert len(mapped.ticket["flagged"]) == 4


def test_map_settings_supports_stapling_when_capability_exists():
    settings = PrintSettings(finishing="staple").model_dump(mode="json")

    mapped = map_settings(settings, printer(staple=True))

    assert "finishing" in mapped.applied_settings
    assert mapped.flagged_settings == []
