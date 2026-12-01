from shop.services.pricing import total


def format_total(items, currency="EUR"):
    return format_amount(total(items), currency)


def format_amount(amount, currency="EUR"):
    return f"{amount:.2f} {currency}"


def parse_amount(text):
    """Parse "12.50 EUR", "EUR 12.50", "12,50" or "-3" into (amount, currency)."""
    text = text.strip()
    if not text:
        raise ValueError("empty amount")
    currency = None
    parts = text.split()
    if len(parts) == 2:
        if parts[0].isalpha():
            currency, text = parts
        elif parts[1].isalpha():
            text, currency = parts
        else:
            raise ValueError("bad amount: " + text)
    elif len(parts) > 2:
        raise ValueError("bad amount: " + text)
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    negative = text.startswith("-")
    value = float(text.lstrip("-"))
    return (-value if negative else value), currency or "EUR"
