"""Zulu POS API client and the import of its records into the ledger.

Zulu is our own POS and the single source of card purchases (Slash) and sales (Tixstock).
The endpoint paths and field names below are PLACEHOLDERS until we have Zulu's API docs:
change ZuluClient's paths and the two `parse_*` functions, nothing else.
"""
import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils.dateparse import parse_date, parse_datetime

from .models import Broker, Purchase, Sale


class ZuluError(Exception):
    pass


class ZuluClient:
    PURCHASES_PATH = "/purchases"  # placeholder
    SALES_PATH = "/sales"          # placeholder

    def __init__(self, base_url=None, api_key=None, timeout=30):
        self.base_url = (base_url or settings.ZULU_API_BASE_URL).rstrip("/")
        self.api_key = api_key or settings.ZULU_API_KEY
        self.timeout = timeout
        if not self.base_url or not self.api_key:
            raise ZuluError("Set ZULU_API_BASE_URL and ZULU_API_KEY.")

    def _get(self, path, params):
        url = f"{self.base_url}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.load(resp)

    def _paged(self, path, since):
        page = 1
        while True:
            data = self._get(path, {"since": since.isoformat() if since else "", "page": page})
            items = data.get("results", data if isinstance(data, list) else [])
            yield from items
            if isinstance(data, list) or not data.get("next"):
                return
            page += 1

    def purchases(self, since=None):
        return self._paged(self.PURCHASES_PATH, since)

    def sales(self, since=None):
        return self._paged(self.SALES_PATH, since)


def _dt(value):
    return value if isinstance(value, datetime) else parse_datetime(value)


def parse_purchase(raw):
    """Map one Zulu purchase record to Purchase fields. Placeholder field names."""
    return {
        "zulu_id": str(raw["id"]),
        "broker_ref": str(raw["broker_ref"]),
        "purchased_at": _dt(raw["purchased_at"]),
        "event_name": raw["event_name"],
        "event_date": parse_date(raw["event_date"]) if raw.get("event_date") else None,
        "quantity": int(raw["quantity"]),
        "cost": Decimal(str(raw["amount"])),
        "merchant": raw.get("merchant", ""),
        "card_name": raw.get("card_name", ""),
        "card_last4": str(raw.get("card_last4", ""))[-4:],
        "refunded": bool(raw.get("refunded", False)),
    }


def parse_sale(raw):
    """Map one Zulu sale record to Sale fields. Placeholder field names."""
    return {
        "zulu_id": str(raw["id"]),
        "broker_ref": str(raw["broker_ref"]),
        "sold_at": _dt(raw["sold_at"]),
        "event_name": raw["event_name"],
        "quantity": int(raw["quantity"]),
        "gross": Decimal(str(raw["sale_price"])),
        "fees": Decimal(str(raw.get("fees", "0"))),
        "payout_received": bool(raw.get("payout_received", False)),
        "purchase_ref": str(raw["purchase_id"]) if raw.get("purchase_id") else None,
    }


@dataclass
class SyncResult:
    created: int = 0
    updated: int = 0
    skipped_unknown_broker: int = 0
    matched: int = 0


def _brokers_by_ref():
    return {b.zulu_ref: b for b in Broker.objects.exclude(zulu_ref__isnull=True)}


@transaction.atomic
def import_purchases(records):
    brokers, result = _brokers_by_ref(), SyncResult()
    for raw in records:
        f = parse_purchase(raw)
        broker = brokers.get(f.pop("broker_ref"))
        if broker is None:
            result.skipped_unknown_broker += 1
            continue
        refunded = f.pop("refunded")
        existing = Purchase.objects.filter(zulu_id=f["zulu_id"]).first()
        if existing is None:
            Purchase.objects.create(broker=broker, status=Purchase.Status.REFUNDED if refunded else Purchase.Status.ACTIVE, **f)
            result.created += 1
        else:
            for k, v in f.items():
                setattr(existing, k, v)
            existing.broker = broker
            if refunded:
                existing.status = Purchase.Status.REFUNDED
            existing.save()  # a manual write-off is kept unless Zulu says refunded
            result.updated += 1
    return result


@transaction.atomic
def import_sales(records):
    brokers, result = _brokers_by_ref(), SyncResult()
    for raw in records:
        f = parse_sale(raw)
        broker = brokers.get(f.pop("broker_ref"))
        if broker is None:
            result.skipped_unknown_broker += 1
            continue
        purchase_ref = f.pop("purchase_ref")
        sale, created = Sale.objects.get_or_create(zulu_id=f["zulu_id"], defaults={"broker": broker, **f})
        if not created:
            for k, v in f.items():
                setattr(sale, k, v)
            sale.broker = broker
            sale.save()
        result.created += created
        result.updated += not created
        if sale.purchase_id is None and auto_match(sale, purchase_ref):
            result.matched += 1
    return result


def remaining(purchase):
    return purchase.quantity - sum(s.quantity for s in purchase.sales.all())


def auto_match(sale, purchase_ref=None):
    """Tie a sale to its purchase. Exact when Zulu gives the purchase id; otherwise only when
    exactly one active purchase by the same broker for the same event has enough tickets left."""
    candidates = Purchase.objects.filter(broker=sale.broker, status=Purchase.Status.ACTIVE).prefetch_related("sales")
    if purchase_ref:
        candidates = candidates.filter(zulu_id=purchase_ref)
    else:
        candidates = candidates.filter(event_name__iexact=sale.event_name, purchased_at__lte=sale.sold_at)
    fits = [p for p in candidates if remaining(p) >= sale.quantity]
    if len(fits) != 1:
        return False  # none or ambiguous: leave it for the review queue
    sale.purchase = fits[0]
    sale.save(update_fields=["purchase"])
    return True
