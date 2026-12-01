from shop.db import repo


def place(order, coupon=None):
    if not order.get("items"):
        raise ValueError("empty order")
    if coupon is not None and not coupon.isalnum():
        raise ValueError("invalid coupon: " + coupon)
    if coupon:
        order["coupon"] = coupon.upper()
    return repo.save(order)
