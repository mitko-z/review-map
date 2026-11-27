from shop.services import orders, pricing
from shop.util.legacy import old_discount


def create_order(payload):
    order = {"items": payload.get("items", []), "customer": payload.get("customer", {})}
    return orders.place(order)


def get_price(payload):
    return old_discount(pricing.total(payload.get("items", [])))
