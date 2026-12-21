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

    def test_loss_is_netted_and_shared_at_the_partner_fee(self):
        p = Purchase.objects.create(broker=self.b, event_name="Flop", quantity=4, cost=D("400"))
        Sale.objects.create(broker=self.b, purchase=p, event_name="Flop", quantity=4, gross=D("300"))
        s = summary_for(self.b)
        self.assertEqual(s.profit, D("-100"))
        self.assertEqual(s.broker_share, D("-50"))
        self.assertEqual(s.our_share, D("-50"))
        self.assertEqual(s.owed_to_broker, D("-50"))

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
        self.assertEqual(s.broker_share, D("50"))   # 150 fee less half the 200 write-off
        self.assertEqual(s.our_share, D("50"))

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
        self.assertContains(r, "Fund overview")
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
        self.assertEqual(self.client.get(reverse("fund")).status_code, 200)
        r = self.client.get(reverse("dashboard"))
        self.assertContains(r, "Net owed to the fund by partners")  # -£12.50: half the £5 loss plus £10 paid
        self.assertContains(r, "One unmatched sale.")


class WaterfallTests(TestCase):
    """Checked against VenuVault_Fund_Waterfall.xlsx and its explanatory notes (base case, US$10m fund)."""

    def terms(self):
        from funding.waterfall import Terms
        return Terms(committed_capital=D("10000000"), setup_costs=D("100000"))

    def test_base_case_year_1_3_5(self):
        from funding.waterfall import projection
        m = D("1000000")
        y1, y3, y5 = (projection(self.terms(), 30, 3, n) for n in (1, 3, 5))
        self.assertEqual([y1.gross_revenue / m, y1.partner_fee / m, y1.admin_charges / m, y1.setup_costs / m,
                          y1.net_distributable_profit / m, y1.investor_return / m, y1.pbmf / m],
                         [D("9"), D("4.5"), D("0.2"), D("0.1"), D("4.2"), D("2.2"), D("2")])
        self.assertEqual((y3.net_distributable_profit / m, y3.pbmf / m), (D("12.9"), D("6.3")))
        self.assertEqual((y5.net_distributable_profit / m, y5.pbmf / m), (D("21.5"), D("10.5")))

    def test_scenarios_from_the_notes(self):
        from funding.waterfall import projection
        cases = {15: ("19.5", "0"), 20: ("22.0", "0.5"), 35: ("24.8", "2.5"), 40: ("28.5", "2.85")}
        for roi, (inv_pct, pbmf) in cases.items():
            y1 = projection(self.terms(), roi, 3, 1)
            self.assertEqual(round(y1.investor_return_pct, 1), D(inv_pct), roi)
            self.assertLess(abs(y1.pbmf / D("1000000") - D(pbmf)), D("0.03"), roi)  # notes round PBMF

    def test_bands_above_the_cap(self):
        from funding.waterfall import Terms, compute
        w = compute(Terms(committed_capital=D("100")), gross_revenue=D("204"))  # 102 after fee, 100 NDP
        self.assertEqual(w.net_distributable_profit, D("100"))
        self.assertEqual(w.tier1_management, D("22"))
        self.assertEqual(w.tier2_shared, D("44"))
        self.assertEqual(w.tier3_management, D("12"))
        self.assertEqual(w.investor_return, D("44"))
        self.assertEqual(w.pbmf, D("56"))

    def test_fund_year_uses_actual_partner_fees_and_investor_pro_rata(self):
        from funding.ledger import fund_year
        from funding.models import FundSettings, Investor
        fs = FundSettings.load(); fs.committed_capital = D("1000"); fs.setup_costs = D("0"); fs.save()
        Investor.objects.create(name="A", feeder="us_lp", commitment=D("750"))
        Investor.objects.create(name="B", feeder="cayman", commitment=D("250"))
        b = make_broker("Alice", "50")
        p = Purchase.objects.create(broker=b, event_name="E", quantity=1, cost=D("1000"), purchased_at=timezone.make_aware(timezone.datetime(2026, 1, 5)))
        Sale.objects.create(broker=b, purchase=p, event_name="E", quantity=1, gross=D("2000"), sold_at=timezone.make_aware(timezone.datetime(2026, 3, 1)))
        out = fund_year(2026, today=timezone.datetime(2026, 12, 31).date())
        w = out["waterfall"]
        self.assertEqual((w.gross_revenue, w.partner_fee, w.admin_charges), (D("1000"), D("500"), D("20")))
        self.assertEqual(w.net_distributable_profit, D("480"))
        self.assertEqual(w.investor_return, D("240"))  # 220 target + half of the 40 above the catch-up band
        self.assertEqual([a for _, a in out["investors"]], [D("180"), D("60")])


class CapitalPositionTests(TestCase):
    def test_available_employed_delta(self):
        from funding.ledger import capital_position
        from funding.models import FundSettings
        fs = FundSettings.load(); fs.committed_capital = D("1000"); fs.save()
        b = make_broker("Alice", "50")
        p = Purchase.objects.create(broker=b, event_name="E", quantity=4, cost=D("400"))
        Sale.objects.create(broker=b, purchase=p, event_name="E", quantity=1, gross=D("150"))
        Purchase.objects.create(broker=b, event_name="Gone", quantity=1, cost=D("99"), status=Purchase.Status.WRITTEN_OFF)
        c = capital_position()
        self.assertEqual((c["available"], c["employed"], c["delta"]), (D("1000"), D("300"), D("700")))
        self.assertEqual(c["utilisation"], D("30"))
        admin = User.objects.create_user(username="boss", password="x-strong-pass-123", is_staff=True)
        self.client.force_login(admin)
        r = self.client.get(reverse("dashboard"))
        self.assertContains(r, "Available to deploy")
        self.assertContains(r, "£700")


class RequestTests(TestCase):
    def setUp(self):
        from funding.models import FundSettings
        self.b = make_broker("Alice", "50")
        self.other = make_broker("Bob", "50")
        self.admin = User.objects.create_user(username="boss", password="x-strong-pass-123", is_staff=True)
        fs = FundSettings.load(); fs.committed_capital = D("100000"); fs.save()

    def funding_post(self, **kw):
        data = {"action": "funding", "fund-event_name": "Big Gig", "fund-event_date": "2027-06-01", "fund-platform": "ticketmaster",
                "fund-accounts": "10", "fund-tickets_per_account": "4", "fund-face_value": "100", "fund-quantity": "40",
                "fund-amount": "4000", "fund-expected_sales": "5200"}
        data.update(kw)
        return self.client.post(reverse("requests"), data)

    def test_broker_submits_and_sees_only_own(self):
        from funding.models import CardRequest, FundingRequest
        CardRequest.objects.create(broker=self.other, cardholder_name="BOB CARD", card_limit=D("10"), purpose="x")
        self.client.force_login(self.b.user)
        self.assertEqual(self.funding_post().status_code, 302)
        r = self.client.post(reverse("requests"), {"action": "card", "card-cardholder_name": "VV ALICE", "card-card_limit": "50000", "card-purpose": "buying"})
        self.assertEqual(r.status_code, 302)
        fr = FundingRequest.objects.get()
        self.assertEqual((fr.broker, fr.status, fr.accounts, fr.expected_revenue), (self.b, "pending", 10, D("1200")))
        page = self.client.get(reverse("requests"))
        self.assertContains(page, "Big Gig")
        self.assertContains(page, "VV ALICE")
        self.assertNotContains(page, "BOB CARD")

    def test_accounts_must_cover_tickets(self):
        from funding.models import FundingRequest
        self.client.force_login(self.b.user)
        r = self.funding_post(**{"fund-accounts": "5"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "only covers 20 tickets")
        self.assertFalse(FundingRequest.objects.exists())

    def test_only_admin_decides(self):
        from funding.models import FundingRequest
        self.client.force_login(self.b.user)
        self.funding_post()
        fr = FundingRequest.objects.get()
        self.assertEqual(self.client.post(reverse("requests"), {"action": "approve", "kind": "funding", "id": fr.pk}).status_code, 403)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("requests"))
        self.assertContains(page, "Capital free to deploy")
        self.client.post(reverse("requests"), {"action": "approve", "kind": "funding", "id": fr.pk, "note": "Panel OK"})
        fr.refresh_from_db()
        self.assertEqual((fr.status, fr.decided_by, fr.decision_note), ("approved", self.admin, "Panel OK"))
