from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .models import BenefitCreditState, Card
from .benefit_catalog import profile_for


class BenefitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("benefit-owner")
        cls.other = get_user_model().objects.create_user("benefit-other")
        cls.card = Card.objects.create(owner=cls.owner, issuer="chase", name="Sapphire Preferred")
        cls.private_card = Card.objects.create(owner=cls.other, issuer="capital_one", name="Venture X")

    def setUp(self):
        self.client.force_login(self.owner)

    def balance_url(self, card=None, key="csp-hotel"):
        return reverse("wallet:credit_balance", args=[(card or self.card).pk, key])

    def payload(self, **overrides):
        return {"allowance": "100.00", "used_amount": "25.00", "period_start": "2026-01-01", "period_end": "2026-12-31", **overrides}

    def test_overview_is_private_read_only_and_defaults_unused(self):
        response = self.client.get(reverse("wallet:benefits"))
        self.assertNotContains(response, "Not marked yet")
        self.assertTrue(all(c["usage"] == "unused" for c in response.context["credits"]))
        self.assertEqual(response.context["credits"][0]["remaining"], Decimal("100.00"))
        self.assertContains(response, "3x points")
        self.assertNotContains(response, "Venture X")
        self.assertEqual(response.context["unverified"], 3)
        self.assertEqual(response.context["statement_remaining"], 0)
        self.assertFalse(BenefitCreditState.objects.exists())
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.client.logout()
        self.assertEqual(self.client.get(reverse("wallet:benefits")).status_code, 302)
        self.assertEqual(self.client.get(self.balance_url()).status_code, 302)

    @patch("wallet.benefit_views.timezone.localdate", return_value=date(2026, 12, 12))
    def test_usage_totals_period_expiry_and_custom_allowance(self, today):
        self.assertEqual(self.client.post(self.balance_url(), self.payload(allowance="50.00")).status_code, 302)
        response = self.client.get(reverse("wallet:benefits"))
        self.assertEqual(response.context["statement_remaining"], Decimal("25.00"))
        self.assertEqual(response.context["unverified"], 2)
        self.assertEqual(self.client.get(self.balance_url()).context["form"]["allowance"].value(), Decimal("50.00"))
        self.client.post(self.balance_url(), self.payload(period_start="2025-01-01", period_end="2025-12-31"))
        response = self.client.get(reverse("wallet:benefits"))
        self.assertEqual(response.context["statement_remaining"], 0)
        self.assertEqual(response.context["unverified"], 3)
        self.assertEqual(BenefitCreditState.objects.count(), 1)

    def test_cannot_edit_other_users_credits_or_forge_catalog_keys(self):
        self.assertEqual(self.client.get(self.balance_url(self.private_card, "vx-travel")).status_code, 404)
        self.assertEqual(self.client.post(self.balance_url(self.private_card, "vx-travel"), self.payload()).status_code, 404)
        self.assertEqual(self.client.post(self.balance_url(key="vx-travel"), self.payload()).status_code, 404)
        self.assertFalse(BenefitCreditState.objects.exists())
        for changes in [{"used_amount": "101"}, {"used_amount": "-1"}, {"allowance": "-1"}, {"period_start": "2027-01-01"}, {"period_end": "invalid"}]:
            response = self.client.post(self.balance_url(), self.payload(**changes))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].errors)
        self.assertFalse(BenefitCreditState.objects.exists())

    def test_credit_updates_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.balance_url(), self.payload()).status_code, 403)

    def test_quick_unused_partial_and_full_usage_needs_no_dates(self):
        url = self.balance_url()
        for status, amount, expected in [("unused", None, "0.00"), ("partial", "30.00", "30.00"), ("full", None, "100.00")]:
            data = {"usage_status": status}
            if amount is not None:
                data["used_amount"] = amount
            self.assertEqual(self.client.post(url, data).status_code, 302)
            state = BenefitCreditState.objects.get(card=self.card)
            self.assertEqual(state.used_amount, Decimal(expected))
            self.assertEqual(state.period_start, date.min)
            self.assertEqual(state.period_end, date.max)
        self.assertEqual(BenefitCreditState.objects.count(), 1)
        self.assertEqual(self.client.post(url, {"usage_status": "unused"}).status_code, 302)
        self.assertEqual(BenefitCreditState.objects.get().remaining, Decimal("100.00"))
        for data in [{"usage_status": "invalid"}, {"usage_status": "partial", "used_amount": "101"}, {"usage_status": "partial", "used_amount": "0"}, {"usage_status": "partial", "used_amount": "NaN"}]:
            self.assertEqual(self.client.post(url, data).status_code, 400)

    def test_partial_single_use_promo_forfeits_remainder(self):
        self.client.post(self.balance_url(key="csp-doordash"), {"usage_status": "partial", "used_amount": "6.00"})
        response = self.client.get(reverse("wallet:benefits"))
        promo = next(c for c in response.context["credits"] if c["key"] == "csp-doordash")
        self.assertEqual(promo["remaining"], 0)
        self.assertEqual(promo["usage"], "partial")
        self.assertContains(response, "Unused promo value forfeited")

    def test_quick_usage_returns_json_without_redirect_and_fallback_has_no_anchor(self):
        response = self.client.post(self.balance_url(), {"usage_status": "partial", "used_amount": "35.00"}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.json()["remaining"], "65.00")
        self.assertTrue(response.json()["saved"])
        self.assertEqual(response.json()["date_label"], "Renews on")
        self.assertNotIn("Location", response.headers)
        response = self.client.post(self.balance_url(), {"usage_status": "full"})
        self.assertEqual(response.headers["Location"], reverse("wallet:benefits"))

    @patch("wallet.benefit_views.timezone.localdate", return_value=date(2026, 12, 12))
    def test_expiration_saved_and_expired_balance_zero_without_losing_usage(self, today):
        url = self.balance_url()
        response = self.client.post(url, {"usage_status": "partial", "used_amount": "30.00", "expires_on": "2026-12-11"}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.json()["remaining"], "0.00")
        self.assertTrue(response.json()["expired"])
        state = BenefitCreditState.objects.get()
        self.assertEqual(state.expires_on, date(2026, 12, 11))
        self.assertEqual(state.used_amount, Decimal("30.00"))
        response = self.client.get(reverse("wallet:benefits"))
        self.assertContains(response, "Expired")
        self.assertEqual(response.context["credits"][0]["usage"], "partial")
        # The displayed expiration/reset date is the exclusive boundary.
        response = self.client.post(url, {"usage_status": "unused", "expires_on": "2026-12-12"}, HTTP_ACCEPT="application/json")
        self.assertTrue(response.json()["expired"])
        self.assertEqual(response.json()["remaining"], "0.00")
        self.assertEqual(self.client.post(url, {"usage_status": "unused", "expires_on": "invalid"}).status_code, 400)

    @patch("wallet.benefit_views.timezone.localdate", return_value=date(2026, 12, 12))
    def test_monthly_default_expiration_and_existing_marks_are_preserved(self, today):
        self.client.post(self.balance_url(), {"usage_status": "full"})
        response = self.client.get(reverse("wallet:benefits"))
        credits = {c["key"]: c for c in response.context["credits"]}
        self.assertEqual(credits["csp-hotel"]["usage"], "full")
        self.assertEqual(credits["csp-doordash"]["usage"], "unused")
        self.assertEqual(credits["csp-doordash"]["expires_on"], date(2027, 1, 1))
        self.assertIsNone(credits["csp-hotel"]["expires_on"])

    @patch("wallet.benefit_views.timezone.localdate", return_value=date(2026, 12, 12))
    def test_anniversary_renewal_and_unused_entry_na(self, today):
        self.card.opened_on = date(2024, 11, 8)
        self.card.save()
        response = self.client.post(self.balance_url(), {"usage_status": "full"}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.json()["credit_date"], "2027-11-08")
        self.assertEqual(response.json()["date_label"], "Renews on")
        state = BenefitCreditState.objects.get()
        self.assertEqual(state.period_start, date(2026, 11, 8))
        self.assertEqual(state.period_end, date(2027, 11, 7))
        response = self.client.post(self.balance_url(key="csp-entry"), {"usage_status": "unused", "expires_on": "2027-01-01"}, HTTP_ACCEPT="application/json")
        self.assertTrue(response.json()["date_na"])
        self.assertEqual(response.json()["credit_date"], "")
        response = self.client.post(self.balance_url(key="csp-entry"), {"usage_status": "full", "used_on": "2026-06-01"}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.json()["credit_date"], "2030-06-01")

    @patch("wallet.benefit_views.timezone.localdate", return_value=date(2026, 12, 12))
    def test_monthly_usage_resets_at_first_of_next_month(self, today):
        self.client.post(self.balance_url(key="csp-doordash"), {"usage_status": "full"})
        today.return_value = date(2027, 1, 1)
        response = self.client.get(reverse("wallet:benefits"))
        credit = next(c for c in response.context["credits"] if c["key"] == "csp-doordash")
        self.assertEqual(credit["usage"], "unused")
        self.assertEqual(credit["remaining"], Decimal("10.00"))
        self.assertEqual(credit["expires_on"], date(2027, 2, 1))

    def test_category_comparison_has_one_winner_and_other_cards_and_valuation_controls(self):
        freedom = Card.objects.create(owner=self.owner, issuer="chase", name="Freedom Unlimited")
        url = reverse("wallet:benefits")
        response = self.client.get(url)
        dining = next(c for c in response.context["category_comparisons"] if c["name"] == "Dining")
        self.assertEqual(dining["winner"]["card"], freedom)
        self.assertEqual(len(dining["cards"]), 2)
        self.assertEqual(dining["winner"]["percentage"], Decimal("3"))
        self.assertContains(response, "Look up a category")
        self.assertContains(response, "aria-expanded=\"false\"")
        response = self.client.get(url, {"chase_cpp": "1.50"})
        dining = next(c for c in response.context["category_comparisons"] if c["name"] == "Dining")
        self.assertEqual(dining["winner"]["card"], self.card)
        self.assertEqual(dining["winner"]["percentage"], Decimal("4.50"))
        other = next(c for c in response.context["category_comparisons"] if c["name"] == "Other travel")
        self.assertTrue(next(r for r in other["cards"] if r["card"] == freedom)["base_rate"])
        self.assertEqual(self.client.get(url, {"capital_one_cpp": "NaN"}).status_code, 400)

    @patch("wallet.benefit_views.timezone.localdate", return_value=date(2026, 12, 12))
    def test_portal_credit_separate_from_statement_credit(self, today):
        self.private_card.owner = self.owner
        self.private_card.save()
        self.client.post(self.balance_url(self.private_card, "vx-travel"), self.payload(allowance="300.00", used_amount="100.00"))
        response = self.client.get(reverse("wallet:benefits"))
        self.assertEqual(response.context["other_remaining"], Decimal("200.00"))
        self.assertEqual(response.context["statement_remaining"], 0)

    def test_known_profiles_and_unknown_cards(self):
        for issuer, name in [("chase", "Freedom Unlimited"), ("chase", "Amazon Prime Visa"), ("chase", "Sapphire Preferred"), ("bofa", "Customized Cash Rewards"), ("capital_one", "Venture X")]:
            self.assertIsNotNone(profile_for(Card(issuer=issuer, name=name)))
        self.assertIsNone(profile_for(Card(issuer="chase", name="Unknown card")))
        self.assertIsNone(profile_for(Card(issuer="bofa", name="Venture X")))
