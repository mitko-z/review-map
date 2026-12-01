def compute_discount(customer, items, coupon=None):
    """Discount in percent for an order."""
    discount = 0
    if customer.get("vip"):
        discount += 10
    elif customer.get("orders", 0) > 10:
        discount += 5
    for item in items:
        if item.get("category") == "clearance":
            discount += 2
        elif item.get("quantity", 0) >= 10 and item.get("price", 0) > 100:
            discount += 3
    if coupon:
        if coupon.startswith("SAVE"):
            discount += 5
        elif coupon == "WELCOME" and not customer.get("orders"):
            discount += 10
    return min(discount, 30)
