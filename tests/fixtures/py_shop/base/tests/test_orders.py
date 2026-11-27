import pytest

from shop.api import routes
from shop.services import orders


def test_create_order_stores_the_order():
    record = routes.create_order({"items": [{"price": 10.0}]})
    assert record.items == [{"price": 10.0}]
    assert record.is_stored()


def test_empty_orders_are_rejected():
    with pytest.raises(ValueError):
        orders.place({"items": []})


def test_cancel_removes_the_order():
    record = orders.place({"items": [{"price": 1.0}]})
    assert orders.cancel(record.order_id)
