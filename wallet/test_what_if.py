from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import Card, MerchantCategoryRule, Statement, Transaction
from .reward_catalog import CARDS, CARD_BY_SLUG
from .reward_simulation import annual_fee_share, reward_tags, simulate
from .spending import merchant_key


OPTIONS = dict(cpp=Decimal("1"), portal="recorded", apple_pay="none", prime="yes", bofa_category="dining", bilt_category="dining", cap_history="imported")


def purchase(day, amount, description="Restaurant", kind="purchase", pk=1):
    return dict(pk=pk, transaction_date=date.fromisoformat(day), amount=Decimal(amount), description=description, kind=kind)


class SimulationTests(SimpleTestCase):
    def estimate(self, rows, card="capital-one-savor", start="2026-01-01", end="2026-12-31", **options):
        return simulate(rows, CARD_BY_SLUG[card], {**OPTIONS, **options}, date.fromisoformat(start), date.fromisoformat(end))

    def test_payments_fees_interest_and_refunds(self):
        rows = [purchase("2026-01-01", "100"), purchase("2026-01-02", "-20", kind="credit"), purchase("2026-01-03", "-1000", kind="payment"), purchase("2026-01-04", "95", kind="fee"), purchase("2026-01-05", "12", kind="interest")]
        result = self.estimate(rows)
        self.assertEqual(result["spend"], Decimal("80"))
        self.assertEqual(result["value"], Decimal("2.40"))
        self.assertEqual(result["count"], 2)
        self.assertEqual(len(result["excluded"]), 3)

    def test_supermarket_cap_prior_history_and_refund_above_cap(self):
        rows = [purchase("2026-01-01", "5500", "RALPHS"), purchase("2026-02-01", "1000", "RALPHS"), purchase("2026-02-02", "-200", "RALPHS", "credit")]
        result = self.estimate(rows, "amex-blue-cash-preferred", start="2026-02-01", end="2026-02-28")
        self.assertEqual(result["value"], Decimal("33"))  # $500 at 6% + $300 at 1%
        self.assertEqual(result["prior_count"], 1)
        fresh = self.estimate(rows, "amex-blue-cash-preferred", start="2026-02-01", end="2026-02-28", cap_history="fresh")
        self.assertEqual(fresh["value"], Decimal("48"))

    def test_shared_bofa_quarter_cap_and_reset(self):
        rows = [purchase("2026-03-01", "2000", "RALPHS"), purchase("2026-03-02", "1000"), purchase("2026-04-01", "1000")]
        result = self.estimate(rows, "bofa-customized-cash")
        self.assertEqual(result["value"], Decimal("90"))  # 40 + 15 + 5 + 30

    def test_calendar_year_caps_reset(self):
        rows = [purchase("2025-12-15", "7000", "RALPHS"), purchase("2026-01-15", "1000", "RALPHS")]
        result = self.estimate(rows, "amex-blue-cash-preferred", start="2025-12-01")
        self.assertEqual(result["value"], Decimal("430"))

    def test_independent_bce_caps(self):
        rows = [purchase("2026-01-01", "7000", "RALPHS"), purchase("2026-01-02", "7000", "SHELL"), purchase("2026-01-03", "7000", "AMAZON")]
        result = self.estimate(rows, "amex-blue-cash-everyday")
        self.assertEqual(result["value"], Decimal("570"))

    def test_apple_pay_prime_and_bilt_choices(self):
        rows = [purchase("2026-01-01", "100", "NIKE"), purchase("2026-01-02", "100", "APPLE.COM/BILL")]
        self.assertEqual(self.estimate(rows, "apple-card")["value"], Decimal("4"))
        self.assertEqual(self.estimate(rows, "apple-card", apple_pay="all")["value"], Decimal("6"))
        rows = [purchase("2026-01-01", "100", "AMAZON")]
        self.assertEqual(self.estimate(rows, "chase-prime-visa")["value"], Decimal("5"))
        self.assertEqual(self.estimate(rows, "chase-prime-visa", prime="no")["value"], Decimal("3"))
        rows = [purchase("2026-01-01", "100")]
        self.assertEqual(self.estimate(rows, "bilt-obsidian")["value"], Decimal("3"))
        self.assertEqual(self.estimate(rows, "bilt-obsidian", bilt_category="groceries")["value"], Decimal("1"))

    def test_wholesale_is_not_supermarket_and_broad_digital_is_not_streaming(self):
        self.assertEqual(reward_tags("COSTCO", "Groceries & household")[0], "wholesale")
        self.assertEqual(reward_tags("ADOBE", "Digital & subscriptions")[0], "other")
        self.assertEqual(self.estimate([purchase("2026-01-01", "100", "COSTCO")], "amex-gold")["value"], Decimal("1"))

    def test_portal_assumption_and_point_valuation(self):
        rows = [purchase("2026-01-01", "100", "HILTON HOTEL")]
        self.assertEqual(self.estimate(rows, "capital-one-venture-x")["value"], Decimal("2"))
        result = self.estimate(rows, "capital-one-venture-x", portal="eligible", cpp=Decimal("1.5"))
        self.assertEqual(result["units"], Decimal("1000"))
        self.assertEqual(result["value"], Decimal("15"))

    def test_daily_fee_proration_handles_leap_year_and_year_boundary(self):
        self.assertEqual(annual_fee_share(Decimal("366"), date(2024, 2, 1), date(2024, 2, 29)), Decimal("29"))
        result = annual_fee_share(Decimal("95"), date(2025, 12, 31), date(2026, 1, 1))
        self.assertEqual(result.quantize(Decimal("0.01")), (Decimal("190")/365).quantize(Decimal("0.01")))

    def test_all_catalog_cards_can_be_simulated(self):
        self.assertEqual(len(CARDS), 21)
        self.assertEqual(len(CARD_BY_SLUG), 21)
        for card in CARDS:
            with self.subTest(card=card.slug):
                self.assertTrue(card.source.startswith("https://"))
                self.assertEqual(self.estimate([purchase("2026-01-01", "100")], card.slug)["count"], 1)


class WhatIfPageTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("scenario-owner")
        self.other = get_user_model().objects.create_user("scenario-other")
        self.card = Card.objects.create(owner=self.owner, issuer="chase", name="Private card")
        other_card = Card.objects.create(owner=self.other, issuer="chase", name="Another owner's private card")
        self.other_card = other_card
        for card, amount in [(self.card, "100"), (other_card, "99999")]:
            statement = Statement.objects.create(card=card, fingerprint=str(card.pk), period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), parser_version="test")
            Transaction.objects.create(statement=statement, transaction_date=date(2026, 1, 10), description="Local merchant", original_description="Local merchant", amount=amount, kind="purchase", source_page=1)
        self.client.force_login(self.owner)

    def test_private_scoped_read_only_and_remembers_categories(self):
        url = reverse("wallet:what_if")
        response = self.client.get(url)
        self.assertContains(response, "What If")
        self.assertNotContains(response, "Another owner's private card")
        self.assertEqual(response.context["estimate"]["spend"], Decimal("100"))
        self.assertEqual(response.context["estimate"]["value"], Decimal("1"))
        MerchantCategoryRule.objects.create(owner=self.owner, merchant_key=merchant_key("Local merchant"), merchant_name="Local merchant", category="Dining")
        response = self.client.get(url)
        self.assertEqual(response.context["estimate"]["value"], Decimal("3"))
        self.assertEqual(Transaction.objects.count(), 2)
        self.assertEqual(Card.objects.count(), 2)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.post(url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_invalid_card_dates_and_values_do_not_run_simulation(self):
        url = reverse("wallet:what_if")
        for params in [{"card": str(self.other_card.pk)}, {"candidate": "made-up"}, {"cpp": "NaN"}, {"cpp": "0"}, {"month": "garbage"}, {"start_date": "0002-01-01"}, {"start_date": "2026-02-02", "end_date": "2026-01-01"}]:
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["what_if_form"].errors)
                self.assertIsNone(response.context["estimate"])

    def test_public_preview_never_queries_financial_tables(self):
        self.client.logout()
        with self.assertNumQueries(0):
            response = self.client.get(reverse("wallet:what_if_preview"))
            self.assertContains(response, "fictional sample data")
            self.assertNotContains(response, "Private card")
            self.assertGreater(response.context["estimate"]["spend"], 0)
        self.assertEqual(self.client.post(reverse("wallet:what_if_preview")).status_code, 405)

    def test_month_and_custom_range_include_both_endpoints(self):
        url = reverse("wallet:what_if")
        response = self.client.get(url, {"start_date": "2026-01-10", "end_date": "2026-01-10", "month": "2026-01"})
        self.assertEqual(response.context["estimate"]["spend"], Decimal("100"))
        response = self.client.get(url, {"start_date": "2026-02-01"})
        self.assertEqual(response.context["estimate"]["count"], 0)
