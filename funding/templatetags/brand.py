"""Brand graphics drawn on the server: the stadium seat chart from the VenuVault deck."""
import math
from decimal import Decimal

from django import template
from django.utils.html import format_html, mark_safe

register = template.Library()

# Stadium geometry (viewBox units). Rings of seats around a capsule-shaped pitch.
CX, CY = 300, 150
HALF_STRAIGHT = 118  # half the length of the straight sides
FIRST_RING, RING_GAP, RINGS = 70, 9.6, 9
SEAT = 6.2


def _point(ring_r, d):
    """Point at distance d along a capsule's perimeter, clockwise from the top-left end of the straight."""
    a, r = HALF_STRAIGHT, ring_r
    arc = math.pi * r
    d = (d + 4 * a + 2 * arc - a) % (4 * a + 2 * arc)
    segs = (a, arc, 2 * a, arc, a)
    if d < segs[0]:
        return CX + d, CY - r, 0
    d -= segs[0]
    if d < segs[1]:
        t = -math.pi / 2 + d / r
        return CX + a + r * math.cos(t), CY + r * math.sin(t), math.degrees(t) + 90
    d -= segs[1]
    if d < segs[2]:
        return CX + a - d, CY + r, 0
    d -= segs[2]
    if d < segs[3]:
        t = math.pi / 2 + d / r
        return CX - a + r * math.cos(t), CY + r * math.sin(t), math.degrees(t) + 90
    d -= segs[3]
    return CX - a + d, CY - r, 0


@register.simple_tag
def stadium(pct, label):
    """A stadium of seats; the first `pct` percent of every ring (clockwise from the top-left) is filled."""
    try:
        share = max(Decimal("0"), min(Decimal(pct), Decimal("100"))) / 100
    except Exception:
        share = Decimal("0")
    seats = []
    for i in range(RINGS):
        r = FIRST_RING + i * RING_GAP
        perimeter = 4 * HALF_STRAIGHT + 2 * math.pi * r
        n = int(perimeter // RING_GAP)
        for k in range(n):
            x, y, rot = _point(r, k * perimeter / n)
            on = k < float(share) * n
            seats.append(
                f'<rect class="{"on" if on else "off"}" x="{x - SEAT / 2:.1f}" y="{y - SEAT / 2:.1f}" width="{SEAT}" height="{SEAT}" rx="1.4"'
                + (f' transform="rotate({rot:.0f} {x:.1f} {y:.1f})"' if rot else "") + "/>"
            )
    value = f"{float(share) * 100:.2f}%"
    return format_html(
        '<svg class="stadium" viewBox="0 0 600 300" role="img" aria-label="{} {}">{}'
        '<text x="300" y="150" class="st-val">{}</text><text x="300" y="182" class="st-lab">{}</text></svg>',
        value, label, mark_safe("".join(seats)), value, label,
    )
