"""Funding ledger.

Money rules, per the VenuVault fund documents (20-23 Nov 2026):
- The master fund finances ticket purchases on our Slash cards; broker partners source the tickets.
- Tixstock distributes the tickets and TXpay settles the sales to the fund; we pay each broker partner.
- Each sale repays the fund's capital first; what is left is revenue (net of losses).
- Broker partners receive their partner fee (50% of revenue by default); the rest goes to the fund.
- Losses are netted into revenue, so they are shared at the same split.
- The fund's own waterfall (admin charges, setup costs, investor and management tiers) is in waterfall.py.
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
        "partner fee % of revenue",
        max_digits=5,
        decimal_places=2,
        default=Decimal("50"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Broker partner's share of revenue (sale proceeds less capital, net of losses). Fund terms: 50%.",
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
        """Broker partner fee: their % of revenue. Losses are netted, so a loss is shared at the same %."""
        profit = self.profit
        if profit is None:
            return None
        return money(profit * self.broker.profit_share_pct / 100)

    @property
    def our_share(self):
        profit = self.profit
        if profit is None:
            return None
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


class FundSettings(models.Model):
    """Fund terms (one row). Defaults are the base case in VenuVault_Fund_Waterfall.xlsx."""

    name = models.CharField(max_length=120, default="VenuVault master fund")
    committed_capital = models.DecimalField("committed capital (£)", max_digits=14, decimal_places=2, default=Decimal("10000000"))
    first_year = models.PositiveIntegerField(default=2026, help_text="Financial year in which one-off setup costs fall (year ends 31 December).")
    setup_costs = models.DecimalField("one-off setup costs (£)", max_digits=12, decimal_places=2, default=Decimal("100000"))
    admin_charge_pct = models.DecimalField("fund admin charges % p.a. of capital", max_digits=5, decimal_places=2, default=Decimal("2"))
    partner_fee_pct = models.DecimalField("default broker partner fee % of revenue", max_digits=5, decimal_places=2, default=Decimal("50"))
    investor_target_pct = models.DecimalField("investor target return % p.a.", max_digits=5, decimal_places=2, default=Decimal("22"))
    catch_up_pct = models.DecimalField("management catch-up band % p.a.", max_digits=5, decimal_places=2, default=Decimal("22"))
    investor_share_above_band_pct = models.DecimalField("investor share above the band %", max_digits=5, decimal_places=2, default=Decimal("50"))
    investor_cap_pct = models.DecimalField("investor return cap % p.a.", max_digits=5, decimal_places=2, default=Decimal("44"))
    roi_per_flip_pct = models.DecimalField("projection: gross ROI per flip %", max_digits=5, decimal_places=2, default=Decimal("30"))
    flips_per_year = models.DecimalField("projection: flips per year", max_digits=4, decimal_places=1, default=Decimal("3"))

    class Meta:
        verbose_name = verbose_name_plural = "fund settings"

    def __str__(self):
        return self.name

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def terms(self):
        from .waterfall import Terms
        return Terms(self.committed_capital, self.partner_fee_pct, self.admin_charge_pct, self.setup_costs,
                     self.investor_target_pct, self.catch_up_pct, self.investor_share_above_band_pct, self.investor_cap_pct)


class Investor(models.Model):
    class Feeder(models.TextChoices):
        US_LP = "us_lp", "US feeder (partnership, US taxable)"
        CAYMAN = "cayman", "Cayman feeder (tax-exempt and non-US)"

    name = models.CharField(max_length=120)
    feeder = models.CharField(max_length=10, choices=Feeder.choices)
    commitment = models.DecimalField("commitment (£)", max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    subscribed_on = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ["-commitment", "name"]

    def __str__(self):
        return self.name


class RequestStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    DECLINED = "declined", "Declined"


class BrokerRequest(models.Model):
    broker = models.ForeignKey(Broker, on_delete=models.PROTECT)
    requested_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=10, choices=RequestStatus.choices, default=RequestStatus.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=255, blank=True)

    class Meta:
        abstract = True
        ordering = ["-requested_at"]

    def decide(self, user, approve, note=""):
        self.status = RequestStatus.APPROVED if approve else RequestStatus.DECLINED
        self.decided_by, self.decided_at, self.decision_note = user, timezone.now(), note
        self.save()


class CardRequest(BrokerRequest):
    """A broker asks for a new Slash card in the fund's name."""

    cardholder_name = models.CharField("name on the card", max_length=120)
    card_limit = models.DecimalField("card limit (£)", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("1"))])
    purpose = models.CharField(max_length=255, help_text="What the card will be used for")
    issued_card_last4 = models.CharField("issued card, last 4 digits", max_length=4, blank=True)

    def __str__(self):
        return f"Card for {self.cardholder_name} ({self.broker})"


class FundingRequest(BrokerRequest):
    """A broker proposes a ticket purchase for the fund to finance. VenuVault approves each deal."""

    class Platform(models.TextChoices):
        TICKETMASTER = "ticketmaster", "Ticketmaster"
        AXS = "axs", "AXS"
        SEE_TICKETS = "see_tickets", "See Tickets"
        CLUB = "club", "Club or venue box office"
        OTHER = "other", "Other"

    event_name = models.CharField(max_length=255)
    event_date = models.DateField()
    venue = models.CharField(max_length=255, blank=True)
    platform = models.CharField("buying on", max_length=20, choices=Platform.choices, default=Platform.TICKETMASTER)
    on_sale_date = models.DateField("on-sale date", blank=True, null=True)
    accounts = models.PositiveIntegerField("number of Ticketmaster accounts", validators=[MinValueValidator(1)],
                                           help_text="Accounts you'll buy from (on the platform above)")
    tickets_per_account = models.PositiveIntegerField("tickets per account", validators=[MinValueValidator(1)])
    ticket_type = models.CharField("seat area or ticket type", max_length=120, blank=True)
    face_value = models.DecimalField("face value per ticket (£)", max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    quantity = models.PositiveIntegerField("total tickets", validators=[MinValueValidator(1)])
    amount = models.DecimalField("funding needed (£)", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("1"))])
    expected_sales = models.DecimalField("expected sales, net of fees (£)", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    notes = models.TextField(blank=True, help_text="Why this deal: demand, comparable sales, timing")

    def __str__(self):
        return f"{self.event_name} ({self.broker})"

    def clean(self):
        if self.accounts and self.tickets_per_account and self.quantity and self.accounts * self.tickets_per_account < self.quantity:
            raise ValidationError({"quantity": f"{self.accounts} accounts × {self.tickets_per_account} tickets only covers {self.accounts * self.tickets_per_account} tickets."})

    @property
    def expected_revenue(self):
        return self.expected_sales - self.amount

    @property
    def expected_roi_pct(self):
        return self.expected_revenue / self.amount * 100 if self.amount else Decimal("0")

    @property
    def expected_partner_fee(self):
        return money(self.expected_revenue * self.broker.profit_share_pct / 100)
