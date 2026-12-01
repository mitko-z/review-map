from shop.db import repo


def place(order):
    if not order.get("items"):
        raise ValueError("empty order")
    return repo.save(order)


def cancel(order_id):
    return repo.delete(order_id)
