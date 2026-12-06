"""Totals for a broker and for the whole book. Everything shown on a dashboard comes from here."""
from dataclasses import dataclass, fields

from django.db.models import Prefetch

from .models import ZERO, Broker, Purchase, Sale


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
            s.broker_share -= loss  # brokers cover losses in full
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
