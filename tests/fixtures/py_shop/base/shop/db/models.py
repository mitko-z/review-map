class Order:
    def __init__(self, order_id, items):
        self.order_id = order_id
        self.items = items

    @classmethod
    def from_dict(cls, data, order_id):
        return cls(order_id, list(data["items"]))

    def is_stored(self):
        from shop.db import repo  # deferred: repo imports this module at load time

        return repo.find(self.order_id) is self
