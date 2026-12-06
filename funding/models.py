"""Funding ledger.

Money rules (agreed Dec 2026):
- We front the capital; brokers buy on our Slash cards.
- Tixstock pays us; we pay each broker their share.
- Each sale repays the cost of the tickets it used, then any profit is split
  by the broker's own percentage.
- No fee or interest on the capital.
- Brokers cover losses in full (sales below cost and unsold stock written off).
"""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

ZERO = Decimal("0.00")
PENNY = Decimal("0.01")


def money(value):
    return Decimal(value).quantize(PENNY, rounding=ROUND_HALF_UP)


class Broker(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="broker")
    name = models.CharField(max_length=120)
    profit_share_pct = models.DecimalField(
        "broker profit share %",
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Broker's share of profit on each sale. We keep the rest.",
    )
    zulu_ref = models.CharField(
        "Zulu broker reference",
        max_length=120,
        unique=True,
        blank=True,
        null=True,
        help_text="How Zulu identifies this broker (e.g. their card or account id).",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Purchase(models.Model):
    """A ticket purchase made on one of our cards (from Zulu / Slash)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REFUNDED = "refunded", "Refunded"
        WRITTEN_OFF = "written_off", "Written off"

    broker = models.ForeignKey(Broker, on_delete=models.PROTECT, related_name="purchases")
    zulu_id = models.CharField(max_length=120, unique=True, blank=True, null=True)
    purchased_at = models.DateTimeField(default=timezone.now)
    event_name = models.CharField(max_length=255)
    event_date = models.DateField(blank=True, null=True)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    cost = models.DecimalField("total cost (£)", max_digits=12, decimal_places=2)
    merchant = models.CharField(max_length=255, blank=True)
    card_name = models.CharField(max_length=120, blank=True, help_text="Name on the Slash card")
    card_last4 = models.CharField(max_length=4, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    written_off_at = models.DateField(blank=True, null=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-purchased_at"]

    def __str__(self):
        return f"{self.event_name} x{self.quantity} ({self.broker})"

    @property
    def unit_cost(self):
        return self.cost / self.quantity

    @property
    def quantity_sold(self):
        return sum(s.quantity for s in self.sales.all())

    @property
    def quantity_unsold(self):
        return max(self.quantity - self.quantity_sold, 0)

    @property
    def unsold_cost(self):
        return money(self.unit_cost * self.quantity_unsold)


class Sale(models.Model):
    """A Tixstock sale (from Zulu). Profit only counts once it is matched to a purchase."""

    broker = models.ForeignKey(Broker, on_delete=models.PROTECT, related_name="sales")
    purchase = models.ForeignKey(
        Purchase, on_delete=models.PROTECT, related_name="sales", blank=True, null=True,
        help_text="The purchase these tickets came from. Unmatched sales are excluded from profit.",
    )
    zulu_id = models.CharField(max_length=120, unique=True, blank=True, null=True)
    sold_at = models.DateTimeField(default=timezone.now)
    event_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    gross = models.DecimalField("sale price (£)", max_digits=12, decimal_places=2)
    fees = models.DecimalField("Tixstock fees (£)", max_digits=12, decimal_places=2, default=ZERO)
    payout_received = models.BooleanField(default=False)

    class Meta:
        ordering = ["-sold_at"]

    def __str__(self):
        return f"{self.event_name} x{self.quantity} sold ({self.broker})"

    def clean(self):
        if self.purchase_id:
            if self.purchase.broker_id != self.broker_id:
                raise ValidationError({"purchase": "That purchase belongs to a different broker."})
            already = sum(s.quantity for s in self.purchase.sales.exclude(pk=self.pk))
            if already + self.quantity > self.purchase.quantity:
                raise ValidationError({"quantity": f"Only {self.purchase.quantity - already} tickets left on that purchase."})

    @property
    def net(self):
        return money(self.gross - self.fees)

    @property
    def is_matched(self):
        return self.purchase_id is not None

    @property
    def cost_basis(self):
        if not self.purchase:
            return None
        return money(self.purchase.unit_cost * self.quantity)

    @property
    def profit(self):
        if not self.purchase:
            return None
        return self.net - self.cost_basis

    @property
    def broker_share(self):
        """Broker's share of profit, or the whole loss when the sale is below cost."""
        profit = self.profit
        if profit is None:
            return None
        if profit <= 0:
            return profit
        return money(profit * self.broker.profit_share_pct / 100)

    @property
    def our_share(self):
        profit = self.profit
        if profit is None:
            return None
        if profit <= 0:
            return ZERO
        return profit - self.broker_share


class Payment(models.Model):
    """Money we have paid to a broker against their share."""

    broker = models.ForeignKey(Broker, on_delete=models.PROTECT, related_name="payments")
    paid_on = models.DateField(default=timezone.localdate)
    amount = models.DecimalField("amount (£)", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    reference = models.CharField(max_length=120, blank=True, help_text="Bank reference")
    note = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_on", "-id"]

    def __str__(self):
        return f"£{self.amount} to {self.broker} on {self.paid_on}"


class Adjustment(models.Model):
    """A manual correction to what a broker is owed. Positive = we owe them more."""

    broker = models.ForeignKey(Broker, on_delete=models.PROTECT, related_name="adjustments")
    made_on = models.DateField(default=timezone.localdate)
    amount = models.DecimalField("amount (£)", max_digits=12, decimal_places=2,
                                 help_text="Positive adds to what we owe the broker; negative takes away.")
    reason = models.CharField(max_length=255)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-made_on", "-id"]

    def __str__(self):
        return f"{self.amount} for {self.broker}: {self.reason}"
