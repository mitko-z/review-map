import pytest

from shop.api import routes
from shop.services import pricing


def test_total_includes_tax():
    assert pricing.total([{"price": 10.0, "quantity": 2}]) == pytest.approx(24.0)


def test_large_orders_get_the_legacy_discount():
    assert routes.get_price({"items": [{"price": 200.0}]}) == pytest.approx(228.0)
