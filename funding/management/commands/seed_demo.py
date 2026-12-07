"""Fill an EMPTY database with a sample fund year so the dashboards can be seen. Never run in production.

Sample fund: £1,000,000 committed by five investors through the two feeders, flipped three times in 2026
(Jan-Apr, May-Aug, Sep-Dec) by three broker partners on a 50% partner fee, at roughly 30% revenue per flip.
"""
from datetime import date, datetime, time
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from funding.models import Broker, CardRequest, FundingRequest, FundSettings, Investor, Payment, Purchase, Sale

PASSWORD = "demo-pass-2026"

BROKERS = {  # username: (name, card last 4)
    "jordan": ("Jordan Tickets", "4137"),
    "priya": ("Priya Events", "4174"),
    "marcus": ("Marcus Resale", "4211"),
}

INVESTORS = [
    ("Northgate Capital LP", "us_lp", "300000", date(2026, 1, 2)),
    ("Meridian Family Office", "cayman", "250000", date(2026, 1, 2)),
    ("Bluewater Endowment", "cayman", "200000", date(2026, 1, 2)),
    ("Alvarez Family Trust", "us_lp", "150000", date(2026, 1, 2)),
    ("Kestrel Partners", "us_lp", "100000", date(2026, 1, 2)),
]

# (broker, event, bought on, event date, qty, cost, [(sold on, qty, sale price, Tixstock fees)], status)
DEALS = [
    # Flip 1: Jan-Apr
    ("jordan", "Six Nations: England v Ireland", date(2026, 1, 8), date(2026, 3, 14), 120, "180000", [(date(2026, 2, 20), 70, "142000", "7100"), (date(2026, 3, 10), 50, "104000", "5200")], "active"),
    ("jordan", "Arena Pop Tour, London", date(2026, 1, 15), date(2026, 4, 2), 200, "160000", [(date(2026, 3, 25), 200, "222000", "11100")], "active"),
    ("priya", "Carabao Cup Final", date(2026, 1, 12), date(2026, 3, 22), 150, "195000", [(date(2026, 3, 15), 150, "262000", "13100")], "active"),
    ("priya", "Snooker Masters Final", date(2026, 1, 20), date(2026, 2, 15), 90, "135000", [(date(2026, 2, 12), 90, "177000", "8850")], "active"),
    ("marcus", "Cheltenham Gold Cup Day", date(2026, 1, 25), date(2026, 3, 13), 110, "170000", [(date(2026, 3, 6), 110, "230000", "11500")], "active"),
    ("marcus", "Indie Rock Weekender", date(2026, 2, 2), date(2026, 4, 18), 160, "160000", [(date(2026, 4, 10), 160, "150000", "7500")], "active"),  # a loss
    # Flip 2: May-Aug
    ("jordan", "FA Cup Final", date(2026, 5, 4), date(2026, 5, 16), 140, "210000", [(date(2026, 5, 14), 140, "290000", "14500")], "active"),
    ("jordan", "Stadium Summer Concert", date(2026, 5, 12), date(2026, 7, 4), 220, "176000", [(date(2026, 6, 25), 220, "238000", "11900")], "active"),
    ("priya", "Wimbledon Men's Final", date(2026, 5, 6), date(2026, 7, 12), 60, "190000", [(date(2026, 7, 8), 60, "262000", "13100")], "active"),
    ("priya", "Arena Comedy Night", date(2026, 5, 20), date(2026, 7, 30), 300, "120000", [(date(2026, 7, 25), 180, "96000", "4800")], "written_off"),
    ("marcus", "F1 British Grand Prix", date(2026, 5, 15), date(2026, 7, 5), 130, "182000", [(date(2026, 6, 30), 130, "251000", "12550")], "active"),
    ("marcus", "Festival Weekend Pass", date(2026, 5, 28), date(2026, 8, 22), 250, "125000", [(date(2026, 8, 15), 250, "168000", "8400")], "active"),
    # Flip 3: Sep-Dec (some stock still unsold)
    ("jordan", "Champions League Group Night", date(2026, 9, 3), date(2026, 11, 4), 150, "195000", [(date(2026, 10, 30), 150, "268000", "13400")], "active"),
    ("jordan", "Six Nations: England v France", date(2026, 10, 20), date(2027, 3, 13), 120, "174000", [(date(2026, 11, 28), 40, "80000", "4000")], "active"),
    ("priya", "Boxing: Heavyweight Title", date(2026, 9, 10), date(2026, 11, 21), 80, "200000", [(date(2026, 11, 15), 80, "272000", "13600")], "active"),
    ("priya", "Christmas Arena Show", date(2026, 10, 1), date(2026, 12, 20), 260, "130000", [(date(2026, 11, 20), 160, "118000", "5900")], "active"),
    ("marcus", "Premier League Derby", date(2026, 9, 14), date(2026, 10, 25), 120, "168000", [(date(2026, 10, 20), 120, "232000", "11600")], "active"),
    ("marcus", "New Year's Eve Fireworks", date(2026, 10, 15), date(2026, 12, 31), 400, "140000", [(date(2026, 11, 30), 150, "84000", "4200")], "active"),
]

PAYMENTS = [  # partner fees paid after flips 1 and 2
    ("jordan", date(2026, 4, 30), "62850", "BACS 0430-J"), ("priya", date(2026, 4, 30), "52975", "BACS 0430-P"),
    ("marcus", date(2026, 4, 30), "15500", "BACS 0430-M"),
    ("jordan", date(2026, 8, 31), "62800", "BACS 0831-J"), ("priya", date(2026, 8, 31), "8000", "BACS 0831-P"),
    ("marcus", date(2026, 8, 31), "51025", "BACS 0831-M"),
]


def at_noon(d):
    return timezone.make_aware(datetime.combine(d, time(12)))


class Command(BaseCommand):
    help = "Load a sample fund year (investors, broker partners, purchases, sales, payments) into an empty database."

    def handle(self, *args, **opts):
        if Broker.objects.exists():
            raise CommandError("Database already has brokers; seed_demo only runs on an empty database.")
        User = get_user_model()
        User.objects.create_superuser("admin", "", PASSWORD, first_name="God", last_name="Admin")
        fs = FundSettings.load()
        fs.name, fs.committed_capital, fs.setup_costs, fs.first_year = "VenuVault master fund (sample)", D("1000000"), D("10000"), 2026
        fs.save()
        for name, feeder, amount, on in INVESTORS:
            Investor.objects.create(name=name, feeder=feeder, commitment=D(amount), subscribed_on=on)

        brokers = {}
        for username, (name, _) in BROKERS.items():
            user = User.objects.create_user(username, "", PASSWORD, first_name=name)
            brokers[username] = Broker.objects.create(user=user, name=name, profit_share_pct=D("50"), zulu_ref=f"Z-{username.upper()}")

        for username, event, bought, event_date, qty, cost, sales, status in DEALS:
            p = Purchase.objects.create(
                broker=brokers[username], event_name=event, purchased_at=at_noon(bought), event_date=event_date,
                quantity=qty, cost=D(cost), merchant="Ticket office", card_name=f"VV {username.upper()}",
                card_last4=BROKERS[username][1], status=status,
                written_off_at=event_date if status == "written_off" else None,
            )
            for sold, sqty, gross, fees in sales:
                Sale.objects.create(broker=brokers[username], purchase=p, event_name=event, sold_at=at_noon(sold),
                                    quantity=sqty, gross=D(gross), fees=D(fees), payout_received=sold < date(2026, 11, 30))
        Sale.objects.create(broker=brokers["marcus"], event_name="Premier League Derby", sold_at=at_noon(date(2026, 12, 3)),
                            quantity=4, gross=D("7600"), fees=D("380"))  # unmatched: shows the review queue
        for username, on, amount, ref in PAYMENTS:
            Payment.objects.create(broker=brokers[username], paid_on=on, amount=D(amount), reference=ref, note="Partner fee")
        admin = User.objects.get(username="admin")
        b = brokers
        approved = dict(status="approved", decided_by=admin)
        FundingRequest.objects.create(broker=b["jordan"], requested_at=at_noon(date(2026, 10, 14)), event_name="Six Nations: England v France",
            event_date=date(2027, 3, 13), venue="Allianz Stadium, Twickenham", platform="ticketmaster", on_sale_date=date(2026, 10, 20),
            accounts=30, tickets_per_account=4, ticket_type="Lower tier", face_value=D("1450"), quantity=120, amount=D("174000"),
            expected_sales=D("228000"), notes="Sold out last two years; resale averaged 1.4x face.", decided_at=at_noon(date(2026, 10, 15)),
            decision_note="Approved by panel", **approved)
        FundingRequest.objects.create(broker=b["priya"], requested_at=at_noon(date(2026, 9, 28)), event_name="Christmas Arena Show",
            event_date=date(2026, 12, 20), venue="O2 Arena", platform="axs", accounts=40, tickets_per_account=8, ticket_type="Floor",
            face_value=D("500"), quantity=260, amount=D("130000"), expected_sales=D("172000"), decided_at=at_noon(date(2026, 9, 30)), **approved)
        FundingRequest.objects.create(broker=b["marcus"], requested_at=at_noon(date(2026, 11, 2)), event_name="Club World Cup Qualifier",
            event_date=date(2027, 1, 18), venue="Wembley Stadium", platform="ticketmaster", accounts=20, tickets_per_account=6,
            face_value=D("950"), quantity=110, amount=D("104500"), expected_sales=D("112000"), notes="Thin margin, uncertain demand.",
            status="declined", decided_by=admin, decided_at=at_noon(date(2026, 11, 4)), decision_note="ROI under 10%: below panel threshold")
        FundingRequest.objects.create(broker=b["jordan"], requested_at=at_noon(date(2026, 12, 4)), event_name="Stadium Summer Tour 2027, night 1",
            event_date=date(2027, 6, 19), venue="Wembley Stadium", platform="ticketmaster", on_sale_date=date(2026, 12, 12),
            accounts=60, tickets_per_account=4, ticket_type="Standing and lower tier", face_value=D("1150"), quantity=240, amount=D("276000"),
            expected_sales=D("372000"), notes="Two nights announced, presale codes on 45 accounts. Similar tour resold at 1.35x.")
        FundingRequest.objects.create(broker=b["priya"], requested_at=at_noon(date(2026, 12, 6)), event_name="Wimbledon 2027, Centre Court Day 9",
            event_date=date(2027, 7, 7), venue="All England Club", platform="other", accounts=12, tickets_per_account=2,
            ticket_type="Centre Court debentures", face_value=D("4800"), quantity=24, amount=D("115200"), expected_sales=D("151000"),
            notes="Debenture holders selling early.")
        CardRequest.objects.create(broker=b["marcus"], requested_at=at_noon(date(2026, 12, 5)), cardholder_name="VV MARCUS 2",
            card_limit=D("150000"), purpose="Second card for the January on-sales")
        CardRequest.objects.create(broker=b["priya"], requested_at=at_noon(date(2026, 1, 6)), cardholder_name="VV PRIYA",
            card_limit=D("250000"), purpose="Main buying card", issued_card_last4="4174", decided_at=at_noon(date(2026, 1, 7)), **approved)
        self.stdout.write(self.style.SUCCESS(f"Demo loaded. Log in as admin, jordan, priya or marcus with password {PASSWORD}"))
