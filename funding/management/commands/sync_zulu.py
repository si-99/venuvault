from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from funding.zulu import ZuluClient, import_purchases, import_sales


class Command(BaseCommand):
    help = "Pull card purchases and Tixstock sales from the Zulu API. Safe to re-run: records are upserted by Zulu id."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=3, help="Look back this many days (default 3). 0 = everything.")

    def handle(self, *args, days, **opts):
        since = timezone.now() - timedelta(days=days) if days else None
        client = ZuluClient()
        p = import_purchases(client.purchases(since))
        s = import_sales(client.sales(since))
        self.stdout.write(self.style.SUCCESS(
            f"Purchases: {p.created} new, {p.updated} updated, {p.skipped_unknown_broker} skipped (unknown broker). "
            f"Sales: {s.created} new, {s.updated} updated, {s.matched} matched, {s.skipped_unknown_broker} skipped."
        ))
