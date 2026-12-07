"""Totals for a broker and for the whole book. Everything shown on a dashboard comes from here."""
from dataclasses import dataclass, fields

from django.db.models import Prefetch

from .models import ZERO, Broker, Purchase, Sale, money


@dataclass
class Summary:
    capital_deployed: object = ZERO   # cost of all non-refunded purchases on our cards
    capital_repaid: object = ZERO     # cost of tickets that have sold (repaid from sale proceeds)
    stock_at_cost: object = ZERO      # unsold, not written off: still owed on the finance
    written_off: object = ZERO        # cost of unsold stock written off (a broker loss)
    sales_net: object = ZERO          # matched sales, net of Tixstock fees
    unmatched_sales_net: object = ZERO
    unmatched_sales_count: int = 0
    profit: object = ZERO             # matched sales profit minus write-offs
    broker_share: object = ZERO       # broker's split of profit, minus all losses
    our_share: object = ZERO
    adjustments: object = ZERO
    paid_to_broker: object = ZERO
    tickets_bought: int = 0
    tickets_sold: int = 0

    @property
    def owed_to_broker(self):
        """Positive: we owe the broker. Negative: the broker owes us."""
        return self.broker_share + self.adjustments - self.paid_to_broker

    def __add__(self, other):
        return Summary(**{f.name: getattr(self, f.name) + getattr(other, f.name) for f in fields(self)})


def brokers_with_data(qs=None):
    qs = qs if qs is not None else Broker.objects.all()
    sales_qs = Sale.objects.select_related("purchase", "broker")
    return qs.prefetch_related(
        Prefetch("purchases", queryset=Purchase.objects.prefetch_related("sales")),
        Prefetch("sales", queryset=sales_qs),
        "payments",
        "adjustments",
    )


def summarise(broker):
    s = Summary()
    for p in broker.purchases.all():
        if p.status == Purchase.Status.REFUNDED:
            continue
        s.capital_deployed += p.cost
        s.tickets_bought += p.quantity
        if p.status == Purchase.Status.WRITTEN_OFF:
            loss = p.unsold_cost
            s.written_off += loss
            s.profit -= loss
            partner_part = money(loss * broker.profit_share_pct / 100)  # losses are netted into revenue
            s.broker_share -= partner_part
            s.our_share -= loss - partner_part
        else:
            s.stock_at_cost += p.unsold_cost

    for sale in broker.sales.all():
        sale.broker = broker  # use the prefetched broker's split
        if not sale.is_matched:
            s.unmatched_sales_net += sale.net
            s.unmatched_sales_count += 1
            continue
        s.tickets_sold += sale.quantity
        s.sales_net += sale.net
        s.capital_repaid += sale.cost_basis
        s.profit += sale.profit
        s.broker_share += sale.broker_share
        s.our_share += sale.our_share

    s.paid_to_broker = sum((p.amount for p in broker.payments.all()), ZERO)
    s.adjustments = sum((a.amount for a in broker.adjustments.all()), ZERO)
    return s


def book_summary(brokers):
    rows = [(b, summarise(b)) for b in brokers]
    total = sum((s for _, s in rows), Summary())
    return rows, total


def fund_year(year, today=None):
    """Actual revenue and partner fees for one financial year (1 Jan - 31 Dec), run through the fund waterfall."""
    from datetime import date
    from decimal import Decimal

    from django.utils import timezone

    from .models import FundSettings, Investor
    from .waterfall import compute

    fs = FundSettings.load()
    today = today or timezone.localdate()
    start, end = date(year, 1, 1), date(year, 12, 31)
    if today < start:
        fraction = Decimal("0")
    elif today >= end:
        fraction = Decimal("1")
    else:
        fraction = Decimal((today - start).days + 1) / Decimal((end - start).days + 1)

    revenue = partner_fees = ZERO
    deals = 0
    for sale in Sale.objects.filter(purchase__isnull=False, sold_at__year=year).select_related("purchase", "broker"):
        revenue += sale.profit
        partner_fees += sale.broker_share
        deals += 1
    for p in Purchase.objects.filter(status=Purchase.Status.WRITTEN_OFF).select_related("broker").prefetch_related("sales"):
        when = p.written_off_at or timezone.localtime(p.purchased_at).date()
        if when.year == year:
            loss = p.unsold_cost
            revenue -= loss
            partner_fees -= money(loss * p.broker.profit_share_pct / 100)

    wf = compute(fs.terms(), revenue, years=fraction or Decimal("1"), include_setup=(year == fs.first_year), partner_fee=partner_fees)
    investors = list(Investor.objects.all())
    committed = sum((i.commitment for i in investors), ZERO)
    allocations = [(i, money(wf.investor_return * i.commitment / committed) if committed else ZERO) for i in investors]
    return {"settings": fs, "year": year, "fraction": fraction, "waterfall": wf, "deals": deals,
            "investors": allocations, "investor_commitments": committed}


def capital_position(rows=None):
    """Capital available (the fund's committed capital), capital employed (cost of tickets bought and not yet
    sold or written off, across all partners) and the delta: capital free to deploy. Negative delta = over-deployed."""
    from decimal import Decimal

    from .models import FundSettings

    if rows is None:
        rows, _ = book_summary(brokers_with_data())
    available = FundSettings.load().committed_capital
    employed = sum((s.stock_at_cost for _, s in rows), ZERO)
    delta = available - employed
    utilisation = (employed / available * 100) if available else Decimal("0")
    by_broker = [(b, s.stock_at_cost, (s.stock_at_cost / available * 100) if available else Decimal("0")) for b, s in rows]
    return {"available": available, "employed": employed, "delta": delta,
            "utilisation": utilisation, "free_pct": max(Decimal("100") - utilisation, Decimal("0")), "bar": min(utilisation, Decimal("100")), "by_broker": by_broker}
