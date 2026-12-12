from app.domains.orders.orders.service import _like, _page_metadata


def test_like_escapes_sql_wildcards_and_escape_character():
    assert _like(r"50%_off\\sale") == r"50\%\_off\\\\sale"


def test_page_metadata_calculates_total_pages():
    assert _page_metadata(page=2, page_size=10, total=21) == {
        "page": 2,
        "page_size": 10,
        "total_items": 21,
        "total_pages": 3,
    }


def test_page_metadata_keeps_one_page_for_empty_results():
    assert _page_metadata(page=1, page_size=10, total=0)["total_pages"] == 1
