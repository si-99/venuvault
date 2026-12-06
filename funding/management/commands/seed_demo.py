"""Fill an EMPTY database with sample brokers and data so the dashboards can be seen. Never run in production."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from funding.models import Adjustment, Broker, Payment, Purchase, Sale

PASSWORD = "demo-pass-2026"

# broker: (username, share %, [(event, days ago bought, qty, cost, [(days ago sold, qty, gross, fees)], status)])
DATA = {
    "Jordan Tickets": ("jordan", "50", [
        ("Champions League Final", 60, 8, "6400", [(30, 4, "5200", "390"), (20, 4, "5600", "420")], "active"),
        ("Wembley Summer Concert", 45, 12, "3600", [(15, 6, "2700", "200")], "active"),
        ("F1 British Grand Prix", 40, 6, "4200", [(10, 6, "6100", "460")], "active"),
        ("Six Nations: England v France", 25, 10, "2500", [], "active"),
    ]),
    "Priya Events": ("priya", "40", [
        ("FA Cup Final", 55, 10, "5000", [(25, 10, "7400", "550")], "active"),
        ("Boxing: Heavyweight Title", 35, 4, "2800", [(12, 4, "2400", "180")], "active"),
        ("Arena Comedy Night", 50, 20, "1200", [(30, 8, "520", "40")], "written_off"),
        ("Wimbledon Day 9", 20, 6, "3000", [(5, 2, "1500", "110")], "active"),
    ]),
    "Marcus Resale": ("marcus", "60", [
        ("Premier League Derby", 30, 6, "1800", [(14, 6, "2900", "220")], "active"),
        ("Festival Weekend Pass", 28, 10, "2500", [(8, 5, "1600", "120")], "active"),
    ]),
}
PAYMENTS = {"jordan": [(18, "2000", "BACS 0412"), (6, "500", "BACS 0419")], "priya": [(10, "500", "BACS 0415")], "marcus": []}


class Command(BaseCommand):
    help = "Load sample brokers, purchases, sales and payments into an empty database."

    def handle(self, *args, **opts):
        if Broker.objects.exists():
            raise CommandError("Database already has brokers; seed_demo only runs on an empty database.")
        now = timezone.now()
        User = get_user_model()
        User.objects.create_superuser("admin", "", PASSWORD, first_name="God", last_name="Admin")
        card = 4100
        for name, (username, pct, purchases) in DATA.items():
            user = User.objects.create_user(username, "", PASSWORD, first_name=name)
            broker = Broker.objects.create(user=user, name=name, profit_share_pct=D(pct), zulu_ref=f"Z-{username.upper()}")
            card += 37
            for event, bought, qty, cost, sales, status in purchases:
                p = Purchase.objects.create(
                    broker=broker, event_name=event, purchased_at=now - timedelta(days=bought),
                    event_date=(now + timedelta(days=30 - bought)).date(), quantity=qty, cost=D(cost),
                    merchant="Ticket office", card_name=f"VV {username.upper()}", card_last4=str(card), status=status,
                )
                for sold, sqty, gross, fees in sales:
                    Sale.objects.create(broker=broker, purchase=p, event_name=event, sold_at=now - timedelta(days=sold),
                                        quantity=sqty, gross=D(gross), fees=D(fees), payout_received=sold > 7)
            for days, amount, ref in PAYMENTS[username]:
                Payment.objects.create(broker=broker, paid_on=(now - timedelta(days=days)).date(), amount=D(amount), reference=ref)
        marcus = Broker.objects.get(user__username="marcus")
        Sale.objects.create(broker=marcus, event_name="Premier League Derby", sold_at=now - timedelta(days=2),
                            quantity=2, gross=D("950"), fees=D("70"))  # unmatched: shows the review queue
        Adjustment.objects.create(broker=Broker.objects.get(user__username="priya"), amount=D("-45"), reason="Card fee on refund")
        self.stdout.write(self.style.SUCCESS(f"Demo loaded. Log in as admin, jordan, priya or marcus with password {PASSWORD}"))
