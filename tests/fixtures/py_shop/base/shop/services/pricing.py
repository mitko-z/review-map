def subtotal(items):
    return sum(item["price"] * item.get("quantity", 1) for item in items)


def total(items, tax_rate=0.2):
    return round(subtotal(items) * (1 + tax_rate), 2)
