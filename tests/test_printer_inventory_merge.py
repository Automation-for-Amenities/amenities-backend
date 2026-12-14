"""Hybrid list_printers status merge (no cupsd)."""
from app.core.config_schema import PrinterCapabilities, PrinterConfig, SystemConfig
from app.domains.printing.ports import LiveQueue
from app.domains.printing.service import PrintingService


class FakeInventory:
    def __init__(self, queues):
        self._queues = queues

    def list_live(self):
        return self._queues


def _svc(inventory):
    cfg = SystemConfig(printers=[
        PrinterConfig(printer_id="prn_01", name="A4", status="online", cups_queue="Front_Desk",
                      capabilities=PrinterCapabilities()),
        PrinterConfig(printer_id="prn_pdf", name="PDF", status="online", cups_queue="prn_pdf",
                      capabilities=PrinterCapabilities()),
    ])
    # session/storage unused for list_printers
    return PrintingService(session=None, config=cfg, storage=None, inventory=inventory)


def test_merge_uses_cups_state():
    inv = FakeInventory([LiveQueue("Front_Desk", "online"), LiveQueue("prn_pdf", "error")])
    rows = {r["printer_id"]: r for r in _svc(inv).list_printers()}
    assert rows["prn_01"]["status"] == "online"
    assert rows["prn_01"]["status_source"] == "cups"
    assert rows["prn_pdf"]["status"] == "error"
    assert rows["prn_pdf"]["status_source"] == "cups"


def test_missing_in_cups_is_offline():
    inv = FakeInventory([LiveQueue("Front_Desk", "online")])
    rows = {r["printer_id"]: r for r in _svc(inv).list_printers()}
    assert rows["prn_pdf"]["status"] == "offline"
    assert rows["prn_pdf"]["status_source"] == "cups"


def test_no_inventory_falls_back_to_config():
    rows = {r["printer_id"]: r for r in _svc(None).list_printers()}
    assert rows["prn_01"]["status"] == "online"
    assert rows["prn_01"]["status_source"] == "config"
