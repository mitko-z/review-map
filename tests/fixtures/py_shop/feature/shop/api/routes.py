from shop.services import orders, pricing
from shop.services.discounts import compute_discount


def create_order(payload):
    order = {"items": payload.get("items", []), "customer": payload.get("customer", {})}
    return orders.place(order, coupon=payload.get("coupon"))


def get_price(payload):
    return pricing.total(payload.get("items", []))


def get_discount(payload):
    return compute_discount(payload.get("customer", {}), payload.get("items", []), payload.get("coupon"))
