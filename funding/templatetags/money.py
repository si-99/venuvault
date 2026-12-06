from decimal import ROUND_HALF_UP, Decimal

from django import template

register = template.Library()


@register.filter
def gbp(value):
    """£22,000 style: whole pounds, thousands separators, minus sign for negatives."""
    if value is None or value == "":
        return "–"
    amount = Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    sign = "−" if amount < 0 else ""
    return f"{sign}£{abs(amount):,.0f}"
