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


@register.filter
def pct1(value):
    """22.0% style."""
    if value is None or value == "":
        return "–"
    return f"{Decimal(value):.1f}%"


@register.filter
def neg_gbp(value):
    """(£4,500) style for deductions in the waterfall."""
    if value is None or value == "":
        return "–"
    amount = Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if amount == 0:
        return "–"
    return f"(£{abs(amount):,.0f})" if amount > 0 else f"£{abs(amount):,.0f}"
