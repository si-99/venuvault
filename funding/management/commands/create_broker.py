from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from funding.models import Broker


class Command(BaseCommand):
    help = "Create a broker with their own login. You'll be prompted for the password."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("name")
        parser.add_argument("share_pct", type=Decimal, help="Broker's profit share, e.g. 50")
        parser.add_argument("--email", default="")
        parser.add_argument("--zulu-ref", default=None)

    @transaction.atomic
    def handle(self, username, name, share_pct, email, zulu_ref, **opts):
        import getpass
        password = getpass.getpass(f"Password for {username}: ")
        user = get_user_model().objects.create_user(username=username, email=email, password=password)
        Broker.objects.create(user=user, name=name, profit_share_pct=share_pct, zulu_ref=zulu_ref)
        self.stdout.write(self.style.SUCCESS(f"Created broker {name} ({share_pct}% share), login '{username}'."))
