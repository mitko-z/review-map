from shop.db.models import Order

_ORDERS = {}


def save(order):
    record = Order.from_dict(order, order_id=len(_ORDERS) + 1)
    _ORDERS[record.order_id] = record
    return record


def find(order_id):
    return _ORDERS.get(order_id)


def delete(order_id):
    return _ORDERS.pop(order_id, None) is not None
