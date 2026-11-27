import pytest

from shop.api import routes
from shop.services import orders


def test_create_order_stores_the_order():
    record = routes.create_order({"items": [{"price": 10.0}]})
    assert record.items == [{"price": 10.0}]
    assert record.total == pytest.approx(12.0)
    assert record.is_stored()


def test_empty_orders_are_rejected():
    with pytest.raises(ValueError):
        orders.place({"items": []})
