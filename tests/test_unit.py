import re
from decimal import Decimal

import pytest

from app.core.config_schema import PricingConfig
from app.domains.orders.drafts.validation import line_price, selected_page_count
from app.shared.print_settings import PrintSettings
from app.shared.rate_limit import FailureLimiter
from app.shared.utils import generate_pickup_code, normalize_pickup_code, sanitize_filename


def test_pickup_codes_unique_and_formatted():  # AC-1.2, AC-7.1
    codes = {generate_pickup_code() for _ in range(10_000)}
    assert len(codes) == 10_000
    assert all(re.fullmatch(r"[2-9A-HJKMNP-Z]{4}(-[2-9A-HJKMNP-Z]{4}){2}", c) for c in codes)
    c = next(iter(codes))
    assert normalize_pickup_code(c.lower().replace("-", " ")) == c
    assert normalize_pickup_code("0000-0000-0000") is None


@pytest.mark.parametrize("value,pages,expected", [("all", 12, 12), ("1-3,5", 8, 4), ("2-4,3-6", 8, 5), ("7", 8, 1)])
def test_page_ranges(value, pages, expected):
    assert selected_page_count(value, pages) == expected


@pytest.mark.parametrize("value", ["0-2", "5-3", "1-9", "abc", "1,,2"])
def test_bad_page_ranges(value):
    with pytest.raises(ValueError):
        selected_page_count(value, 8)


def test_pricing_matches_catalogue_examples():  # AC-9.4
    p = PricingConfig()
    s1 = PrintSettings(copies=2)
    s2 = PrintSettings(paper_size="A3", colour_mode="colour", sides="single", page_range="1-5")
    assert line_price(s1, 12, p) == Decimal("48.00")
    assert line_price(s2, 8, p) == Decimal("150.00")
    assert line_price(PrintSettings(finishing="staple", copies=2), 4, p) == Decimal("18.00")


def test_filename_sanitised():
    assert sanitize_filename("../../etc/pass<wd>.pdf") == "pass_wd_.pdf"


def test_limiter():
    t = [0.0]
    lim = FailureLimiter(2, 60, clock=lambda: t[0])
    lim.record("x"); lim.record("x")
    assert lim.retry_after("x") == 60
    t[0] = 61
    assert lim.retry_after("x") is None
