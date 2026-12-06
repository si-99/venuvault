from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from funding.ledger import book_summary, brokers_with_data, summarise
from funding.models import Adjustment, Broker, Payment, Purchase, Sale
from funding.templatetags.money import gbp
from funding.zulu import import_purchases, import_sales

User = get_user_model()
NOW = timezone.now()


def make_broker(name, pct, ref=None):
    user = User.objects.create_user(username=name.lower(), password="x-strong-pass-123")
    return Broker.objects.create(user=user, name=name, profit_share_pct=D(pct), zulu_ref=ref)


def summary_for(broker):
    return summarise(brokers_with_data(Broker.objects.filter(pk=broker.pk)).get())


class MoneyFormatTests(TestCase):
    def test_whole_pounds_with_commas(self):
        self.assertEqual(gbp(D("22000")), "£22,000")
        self.assertEqual(gbp(D("1499.50")), "£1,500")
        self.assertEqual(gbp(D("-1500")), "−£1,500")
        self.assertEqual(gbp(None), "–")


class LedgerTests(TestCase):
    def setUp(self):
        self.b = make_broker("Alice", "50")

    def test_design_doc_example(self):
        p = Purchase.objects.create(broker=self.b, event_name="Final", quantity=10, cost=D("10000"))
        Sale.objects.create(broker=self.b, purchase=p, event_name="Final", quantity=10, gross=D("14000"), fees=D("1000"))
        s = summary_for(self.b)
        self.assertEqual(s.capital_repaid, D("10000"))
        self.assertEqual(s.profit, D("3000"))
        self.assertEqual(s.broker_share, D("1500"))
        self.assertEqual(s.our_share, D("1500"))
        self.assertEqual(s.owed_to_broker, D("1500"))
        self.assertEqual(s.stock_at_cost, D("0"))

    def test_split_is_per_broker(self):
        b2 = make_broker("Bob", "30")
        p = Purchase.objects.create(broker=b2, event_name="Gig", quantity=2, cost=D("200"))
        Sale.objects.create(broker=b2, purchase=p, event_name="Gig", quantity=2, gross=D("300"))
        s = summary_for(b2)
        self.assertEqual(s.broker_share, D("30"))
        self.assertEqual(s.our_share, D("70"))

    def test_broker_covers_loss_in_full(self):
        p = Purchase.objects.create(broker=self.b, event_name="Flop", quantity=4, cost=D("400"))
        Sale.objects.create(broker=self.b, purchase=p, event_name="Flop", quantity=4, gross=D("300"))
        s = summary_for(self.b)
        self.assertEqual(s.profit, D("-100"))
        self.assertEqual(s.broker_share, D("-100"))
        self.assertEqual(s.our_share, D("0"))
        self.assertEqual(s.owed_to_broker, D("-100"))

    def test_part_sold_then_written_off(self):
        p = Purchase.objects.create(broker=self.b, event_name="Cup", quantity=4, cost=D("400"))
        Sale.objects.create(broker=self.b, purchase=p, event_name="Cup", quantity=2, gross=D("500"))
        s = summary_for(self.b)
        self.assertEqual(s.stock_at_cost, D("200"))
        self.assertEqual(s.broker_share, D("150"))
        p.status = Purchase.Status.WRITTEN_OFF
        p.save()
        s = summary_for(self.b)
        self.assertEqual(s.stock_at_cost, D("0"))
        self.assertEqual(s.written_off, D("200"))
        self.assertEqual(s.profit, D("100"))
        self.assertEqual(s.broker_share, D("-50"))  # 150 share minus the full 200 write-off
        self.assertEqual(s.our_share, D("150"))

    def test_refunded_purchase_ignored(self):
        Purchase.objects.create(broker=self.b, event_name="X", quantity=1, cost=D("99"), status=Purchase.Status.REFUNDED)
        self.assertEqual(summary_for(self.b).capital_deployed, D("0"))

    def test_unmatched_sale_excluded_from_profit(self):
        Sale.objects.create(broker=self.b, event_name="Y", quantity=1, gross=D("80"))
        s = summary_for(self.b)
        self.assertEqual(s.profit, D("0"))
        self.assertEqual(s.unmatched_sales_count, 1)
        self.assertEqual(s.unmatched_sales_net, D("80"))

    def test_payments_and_adjustments(self):
        p = Purchase.objects.create(broker=self.b, event_name="Z", quantity=1, cost=D("100"))
        Sale.objects.create(broker=self.b, purchase=p, event_name="Z", quantity=1, gross=D("1100"))
        Payment.objects.create(broker=self.b, amount=D("300"))
        Adjustment.objects.create(broker=self.b, amount=D("-20"), reason="card fee")
        s = summary_for(self.b)
        self.assertEqual(s.broker_share, D("500"))
        self.assertEqual(s.owed_to_broker, D("180"))

    def test_book_totals(self):
        b2 = make_broker("Bob", "40")
        for b in (self.b, b2):
            p = Purchase.objects.create(broker=b, event_name="E", quantity=1, cost=D("100"))
            Sale.objects.create(broker=b, purchase=p, event_name="E", quantity=1, gross=D("200"))
        rows, total = book_summary(brokers_with_data())
        self.assertEqual(len(rows), 2)
        self.assertEqual(total.profit, D("200"))
        self.assertEqual(total.broker_share, D("90"))
        self.assertEqual(total.our_share, D("110"))

    def test_cannot_oversell_or_cross_brokers(self):
        b2 = make_broker("Bob", "40")
        p = Purchase.objects.create(broker=self.b, event_name="E", quantity=2, cost=D("100"))
        with self.assertRaises(ValidationError):
            Sale(broker=self.b, purchase=p, event_name="E", quantity=3, gross=D("1")).full_clean()
        with self.assertRaises(ValidationError):
            Sale(broker=b2, purchase=p, event_name="E", quantity=1, gross=D("1")).full_clean()


class AccessTests(TestCase):
    def setUp(self):
        self.alice = make_broker("Alice", "50")
        self.bob = make_broker("Bob", "50")
        Purchase.objects.create(broker=self.alice, event_name="AliceOnly", quantity=1, cost=D("10"))
        Purchase.objects.create(broker=self.bob, event_name="BobOnly", quantity=1, cost=D("10"))
        Payment.objects.create(broker=self.bob, amount=D("77"), reference="BOBREF")
        self.admin = User.objects.create_user(username="boss", password="x-strong-pass-123", is_staff=True)

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_broker_sees_only_own_rows(self):
        self.client.force_login(self.alice.user)
        r = self.client.get(reverse("purchases") + f"?broker={self.bob.pk}")
        self.assertContains(r, "AliceOnly")
        self.assertNotContains(r, "BobOnly")
        r = self.client.get(reverse("payments"))
        self.assertNotContains(r, "BOBREF")
        self.assertEqual(self.client.get(reverse("broker_detail", args=[self.bob.pk])).status_code, 403)
        self.assertContains(self.client.get(reverse("dashboard")), "Alice")

    def test_admin_sees_everyone(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("dashboard"))
        self.assertContains(r, "All brokers")
        self.assertContains(r, "Bob")
        self.assertContains(self.client.get(reverse("purchases")), "BobOnly")
        self.assertEqual(self.client.get(reverse("broker_detail", args=[self.bob.pk])).status_code, 200)

    def test_user_without_broker_is_refused(self):
        u = User.objects.create_user(username="nobody", password="x-strong-pass-123")
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 403)


class ZuluImportTests(TestCase):
    def setUp(self):
        self.b = make_broker("Alice", "50", ref="Z-ALICE")

    def purchase(self, **kw):
        return {"id": "P1", "broker_ref": "Z-ALICE", "purchased_at": (NOW - timedelta(days=2)).isoformat(),
                "event_name": "Final", "quantity": 4, "amount": "400.00", "card_last4": "1234", **kw}

    def sale(self, **kw):
        return {"id": "S1", "broker_ref": "Z-ALICE", "sold_at": NOW.isoformat(), "event_name": "Final",
                "quantity": 2, "sale_price": "300", "fees": "30", **kw}

    def test_upsert_and_unknown_broker(self):
        r = import_purchases([self.purchase(), self.purchase(id="P9", broker_ref="NOPE")])
        self.assertEqual((r.created, r.skipped_unknown_broker), (1, 1))
        r = import_purchases([self.purchase(amount="420.00")])
        self.assertEqual(r.updated, 1)
        self.assertEqual(Purchase.objects.get(zulu_id="P1").cost, D("420.00"))

    def test_sale_auto_matches_single_candidate(self):
        import_purchases([self.purchase()])
        r = import_sales([self.sale()])
        self.assertEqual(r.matched, 1)
        self.assertEqual(Sale.objects.get(zulu_id="S1").purchase.zulu_id, "P1")

    def test_ambiguous_sale_left_for_review(self):
        import_purchases([self.purchase(), self.purchase(id="P2")])
        r = import_sales([self.sale()])
        self.assertEqual(r.matched, 0)
        self.assertIsNone(Sale.objects.get(zulu_id="S1").purchase)

    def test_exact_match_by_purchase_id(self):
        import_purchases([self.purchase(), self.purchase(id="P2")])
        r = import_sales([self.sale(purchase_id="P2")])
        self.assertEqual(r.matched, 1)
        self.assertEqual(Sale.objects.get(zulu_id="S1").purchase.zulu_id, "P2")


class PageRenderTests(TestCase):
    def test_every_page_renders_for_both_roles(self):
        b = make_broker("Alice", "50")
        p = Purchase.objects.create(broker=b, event_name="Final", quantity=2, cost=D("100"), card_last4="1234")
        Sale.objects.create(broker=b, purchase=p, event_name="Final", quantity=1, gross=D("45"))
        Sale.objects.create(broker=b, event_name="Other", quantity=1, gross=D("50"))
        Payment.objects.create(broker=b, amount=D("10"))
        admin = User.objects.create_user(username="boss", password="x-strong-pass-123", is_staff=True)
        for user in (b.user, admin):
            self.client.force_login(user)
            for name in ("dashboard", "purchases", "sales", "payments"):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
            self.assertEqual(self.client.get(reverse("sales") + "?unmatched=1").status_code, 200)
        r = self.client.get(reverse("dashboard"))
        self.assertContains(r, "Net owed to us by brokers")  # -£15: £5 loss plus £10 paid
        self.assertContains(r, "not yet matched")
