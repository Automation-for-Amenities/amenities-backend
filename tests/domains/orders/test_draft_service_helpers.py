from types import SimpleNamespace

import pytest

from app.domains.orders.drafts.service import DraftService
from app.shared.exceptions import AppError


def _item(item_id: str, *, overridden: bool = False, settings: dict | None = None):
    return SimpleNamespace(id=item_id, overridden=overridden, settings=settings or {})


def test_select_items_preserves_requested_order_and_removes_duplicates():
    first = _item("first")
    second = _item("second")

    selected = DraftService._select_items([first, second], ["second", "first", "second"])

    assert selected == [second, first]


def test_select_items_rejects_unknown_ids():
    with pytest.raises(AppError) as error:
        DraftService._select_items([_item("known")], ["missing"])

    assert error.value.status_code == 404
    assert error.value.code == "NOT_FOUND"


def test_conflicting_overrides_only_returns_items_that_would_change():
    settings = {"copies": 2}
    items = [
        _item("same", overridden=True, settings=settings.copy()),
        _item("different", overridden=True, settings={"copies": 1}),
        _item("inherited", overridden=False, settings={"copies": 1}),
    ]

    assert DraftService._conflicting_overrides(items, settings) == ["different"]
