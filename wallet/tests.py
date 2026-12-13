from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .models import Card, Statement, Transaction, MerchantCategoryRule
from datetime import date


class WalletAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = get_user_model().objects.create_user("alice", password="Unique-test-passphrase-392!")
        cls.bob = get_user_model().objects.create_user("bob", password="Another-test-passphrase-918!")
        cls.alice_card = Card.objects.create(owner=cls.alice, name="Alice private card", issuer="chase", annual_fee="95.00", credit_limit="5000.00")
        cls.bob_card = Card.objects.create(owner=cls.bob, name="Bob private card", issuer="bofa", annual_fee="200.00", credit_limit="9000.00")

    def test_anonymous_wallet_routes_require_login(self):
        for url in [reverse("wallet:dashboard"), reverse("wallet:card_add"), reverse("wallet:card_edit", args=[self.alice_card.pk])]:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
                self.assertEqual(self.client.post(url, {}).status_code, 302)

    def test_dashboard_only_displays_owner_data_and_prevents_caching(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("wallet:dashboard"))
        self.assertContains(response, "Alice private card")
        self.assertNotContains(response, "Bob private card")
        self.assertEqual(response.context["annual_fees"], Decimal("95.00"))
        self.assertEqual(response.context["total_credit_limit"], Decimal("5000.00"))
        self.assertContains(response, "$5,000.00")
        self.assertNotContains(response, "$9,000.00")
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_other_users_card_cannot_be_read_or_edited(self):
        self.client.force_login(self.alice)
        url = reverse("wallet:card_edit", args=[self.bob_card.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"name": "Stolen", "issuer": "chase", "annual_fee": "0"}).status_code, 404)
        self.bob_card.refresh_from_db()
        self.assertEqual(self.bob_card.name, "Bob private card")
        self.assertEqual(self.bob_card.owner, self.bob)

    def test_card_creation_ignores_submitted_owner(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse("wallet:card_add"), {
            "name": "New card", "issuer": "capital_one", "last_four": "1234",
            "annual_fee": "0.00", "owner": self.bob.pk,
        })
        self.assertRedirects(response, reverse("wallet:dashboard"))
        self.assertEqual(Card.objects.get(name="New card").owner, self.alice)

    def test_invalid_card_data_is_rejected(self):
        self.client.force_login(self.alice)
        for changes in [{"last_four": "1234567890123456"}, {"annual_fee": "-1"}, {"credit_limit": "-1"}, {"issuer": "unknown"}]:
            with self.subTest(changes=changes):
                response = self.client.post(reverse("wallet:card_add"), {
                    "name": "Invalid", "issuer": "chase", "annual_fee": "0", **changes,
                })
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertFalse(Card.objects.filter(name="Invalid").exists())

    def test_owner_can_edit_card(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse("wallet:card_edit", args=[self.alice_card.pk]), {
            "name": "Renamed", "issuer": "chase", "annual_fee": "100.00",
            "credit_limit": "5000.00",
            "next_annual_fee_on": "2027-06-15",
        })
        self.assertRedirects(response, reverse("wallet:dashboard"))
        self.alice_card.refresh_from_db()
        self.assertEqual(self.alice_card.name, "Renamed")
        self.assertEqual(self.alice_card.credit_limit, Decimal("5000.00"))
        self.assertContains(self.client.get(reverse("wallet:dashboard")), "$5,000.00")
        self.assertEqual(str(self.alice_card.next_annual_fee_on), "2027-06-15")

    def test_real_login_and_post_logout(self):
        response = self.client.post(reverse("login"), {"username": "alice", "password": "Unique-test-passphrase-392!"})
        self.assertRedirects(response, reverse("wallet:dashboard"))
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertEqual(self.client.get(reverse("wallet:dashboard")).status_code, 302)

    def test_mutations_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.alice)
        self.assertEqual(client.post(reverse("wallet:card_add"), {}).status_code, 403)
        self.assertEqual(client.post(reverse("logout")).status_code, 403)

    def test_login_does_not_redirect_to_an_external_host(self):
        response = self.client.post(reverse("login"), {
            "username": "alice", "password": "Unique-test-passphrase-392!", "next": "https://example.org/",
        })
        self.assertRedirects(response, reverse("wallet:dashboard"))

    def test_public_signup_is_unavailable(self):
        self.assertEqual(self.client.get("/accounts/signup/").status_code, 404)

    def test_password_change_page_and_admin_access(self):
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(reverse("password_change")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)


class CardTransactionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("transaction-viewer")
        cls.other = get_user_model().objects.create_user("other-viewer")
        cls.card = Card.objects.create(owner=cls.owner, issuer="chase", name="Primary card")
        cls.second_card = Card.objects.create(owner=cls.owner, issuer="bofa", name="Second card")
        cls.other_card = Card.objects.create(owner=cls.other, issuer="chase", name="Private unrelated card")
        for index, card in enumerate([cls.card, cls.second_card, cls.other_card]):
            statement = Statement.objects.create(
                card=card, fingerprint=str(index) * 64, period_start=date(2026, 1, 1),
                period_end=date(2026, 1, 31), parser_version="test",
            )
            Transaction.objects.bulk_create([
                Transaction(
                    statement=statement, transaction_date=date(2026, 1, 10),
                    description=f"card-{index}-purchase-{number}", original_description="Sample", amount="1.00", kind="purchase", source_page=1,
                ) for number in range(55 if index == 0 else 1)
            ])
        cls.statement = cls.card.statements.get()
        next_statement = Statement.objects.create(
            card=cls.card, fingerprint="x" * 64, period_start=date(2026, 2, 1),
            period_end=date(2026, 2, 28), parser_version="test",
        )
        Transaction.objects.create(
            statement=next_statement, transaction_date=date(2026, 2, 10), description="Newest purchase",
            original_description="Newest purchase", amount="2.00", kind="purchase", source_page=1,
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_card_page_includes_all_statements_but_only_selected_card(self):
        response = self.client.get(reverse("wallet:card_transactions", args=[self.card.pk]))
        self.assertContains(response, "Newest purchase")
        self.assertContains(response, "card-0-purchase-")
        self.assertNotContains(response, "card-1-purchase-")
        self.assertNotContains(response, "Private unrelated card")
        self.assertEqual(response.context["page"].paginator.count, 56)
        self.assertEqual(len(response.context["page"]), 50)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_pagination_and_card_selector(self):
        response = self.client.get(reverse("wallet:transactions"), {"card": self.card.pk, "page": 2})
        self.assertEqual(len(response.context["page"]), 6)
        self.assertEqual(response.context["card"], self.card)
        response = self.client.get(reverse("wallet:transactions"), {"card": self.second_card.pk})
        self.assertContains(response, "card-1-purchase-0")
        self.assertNotContains(response, "Newest purchase")
        response = self.client.get(reverse("wallet:transactions"))
        self.assertContains(response, "All transactions")
        self.assertEqual(response.context["page"].paginator.count, 57)
        self.assertNotContains(response, "Private unrelated card")

    def test_month_filter_preserves_pagination_and_summary_uses_all_matching_rows(self):
        response = self.client.get(reverse("wallet:transactions"), {"card": self.card.pk, "month": "2026-01"})
        self.assertEqual(response.context["page"].paginator.count, 55)
        self.assertEqual(response.context["spending"]["total"], Decimal("55.00"))
        self.assertEqual(response.context["spending"]["average"], Decimal("55.00"))
        self.assertContains(response, "month=2026-01")
        self.assertNotContains(response, "Newest purchase")
        self.assertNotContains(response, '>Posted</th>')
        response = self.client.get(reverse("wallet:transactions"), {"month": "2026-03"})
        self.assertEqual(response.context["page"].paginator.count, 0)
        self.assertContains(response, "Show all transactions")
        self.assertEqual(self.client.get(reverse("wallet:transactions"), {"month": "2026-13"}).status_code, 400)
        self.assertEqual(self.client.get(reverse("wallet:transactions"), {"month": "2026-1"}).status_code, 400)

    def test_date_range_includes_endpoints_preserves_pagination_and_all_rows_summary(self):
        response = self.client.get(reverse("wallet:transactions"), {
            "card": self.card.pk, "start_date": "2026-01-10", "end_date": "2026-02-10", "page": 2,
        })
        self.assertEqual(response.context["page"].paginator.count, 56)
        self.assertEqual(response.context["spending"]["total"], Decimal("57.00"))
        self.assertEqual(response.context["spending"]["average"], Decimal("28.50"))
        self.assertContains(response, "start_date=2026-01-10")
        self.assertContains(response, "end_date=2026-02-10")
        self.assertNotContains(response, "Private unrelated card")
        self.assertEqual(len(response.context["page"]), 6)

    def test_date_range_overrides_month_and_supports_open_bounds(self):
        url = reverse("wallet:card_transactions", args=[self.card.pk])
        response = self.client.get(url, {"month": "2026-01", "start_date": "2026-02-10"})
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertContains(response, "Newest purchase")
        self.assertEqual(response.context["selected_month"], "")
        self.assertContains(response, "PERIOD SPENDING")
        response = self.client.get(url, {"end_date": "2026-01-10"})
        self.assertEqual(response.context["page"].paginator.count, 55)
        response = self.client.get(url, {"start_date": "2026-01-10", "end_date": "2026-01-10"})
        self.assertEqual(response.context["page"].paginator.count, 55)
        response = self.client.get(url, {"start_date": "2026-01-11", "end_date": "2026-02-09"})
        self.assertEqual(response.context["page"].paginator.count, 0)

    def test_range_average_includes_selected_empty_months(self):
        response = self.client.get(reverse("wallet:card_transactions", args=[self.card.pk]), {
            "start_date": "2026-01-01", "end_date": "2026-03-31",
        })
        self.assertEqual(response.context["spending"]["months"], 3)
        self.assertEqual(response.context["spending"]["average"], Decimal("19.00"))
        self.assertEqual(sum(c["amount"] for c in response.context["spending"]["categories"]), Decimal("57.00"))

    def test_date_ranges_reject_invalid_values_and_reversed_order(self):
        url = reverse("wallet:transactions")
        for data in [{"start_date": "2026-02-30"}, {"end_date": "2026-1-1"}, {"start_date": "invalid"},
                     {"start_date": "2026-02-01", "end_date": "2026-01-01"}]:
            with self.subTest(data=data):
                self.assertEqual(self.client.get(url, data).status_code, 400)

    def test_category_save_redirect_preserves_date_filters(self):
        target = reverse("wallet:transactions") + f"?card={self.card.pk}&start_date=2026-01-01&end_date=2026-01-31&page=2"
        row = self.statement.transactions.first()
        response = self.client.post(reverse("wallet:transaction_category", args=[row.pk]), {"category": "Dining", "return_to": target})
        self.assertEqual(response.headers["Location"], target)

    def test_all_month_summary_is_scoped_and_independent_of_current_page(self):
        response = self.client.get(reverse("wallet:card_transactions", args=[self.card.pk]), {"page": 2})
        self.assertEqual(response.context["spending"]["total"], Decimal("57.00"))
        self.assertEqual(response.context["spending"]["average"], Decimal("28.50"))
        self.assertEqual(response.context["spending"]["months"], 2)
        response = self.client.get(reverse("wallet:transactions"))
        self.assertEqual(response.context["spending"]["total"], Decimal("58.00"))

    def test_card_transactions_require_login_and_ownership(self):
        self.assertEqual(self.client.get(reverse("wallet:card_transactions", args=[self.other_card.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("wallet:transactions"), {"card": self.other_card.pk}).status_code, 404)
        self.assertEqual(self.client.get(reverse("wallet:transactions"), {"card": "invalid"}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("wallet:card_transactions", args=[self.card.pk])).status_code, 302)

    def test_old_statement_link_redirects_to_card_transaction_history(self):
        self.assertRedirects(
            self.client.get(reverse("wallet:statement_detail", args=[self.statement.pk])),
            reverse("wallet:card_transactions", args=[self.card.pk]),
        )

    def test_merchant_category_is_remembered_across_cards_refunds_and_future_transactions(self):
        first = Transaction.objects.create(statement=self.statement, transaction_date=date(2026, 1, 15), description="STARBUCKS STORE 111 LOS ANGELES CA", original_description="Sample", amount="10.00", kind="purchase", source_page=1)
        second = Transaction.objects.create(statement=self.second_card.statements.get(), transaction_date=date(2026, 1, 16), description="Starbucks Store 222 FRESNO CA", original_description="Sample", amount="-2.00", kind="credit", source_page=1)
        response = self.client.post(reverse("wallet:transaction_category", args=[first.pk]), {"category": "Shopping"}, HTTP_ACCEPT="application/json")
        self.assertJSONEqual(response.content, {"saved": True})
        self.assertEqual(MerchantCategoryRule.objects.get(owner=self.owner).category, "Shopping")
        # A later import automatically uses the saved merchant rule.
        future = Transaction.objects.create(statement=self.statement, transaction_date=date(2026, 1, 17), description="STARBUCKS STORE 333 SAN DIEGO CA", original_description="Sample", amount="5.00", kind="purchase", source_page=1)
        response = self.client.get(reverse("wallet:transactions"), {"month": "2026-01"})
        # Inspect categories by filtering cards so the transactions are on page 1.
        response = self.client.get(reverse("wallet:card_transactions", args=[self.second_card.pk]))
        labels = {row.pk: row.category_label for row in response.context["page"]}
        self.assertEqual(labels[second.pk], "Shopping")
        response = self.client.get(reverse("wallet:card_transactions", args=[self.card.pk]))
        labels = {row.pk: row.category_label for row in response.context["page"]}
        self.assertEqual(labels[first.pk], "Shopping")
        self.assertEqual(labels[future.pk], "Shopping")
        categories = {item["name"]: item["amount"] for item in response.context["spending"]["categories"]}
        self.assertEqual(categories["Shopping"], Decimal("15.00"))
        self.client.post(reverse("wallet:transaction_category", args=[first.pk]), {"category": ""}, HTTP_ACCEPT="application/json")
        self.assertFalse(MerchantCategoryRule.objects.filter(owner=self.owner).exists())
        response = self.client.get(reverse("wallet:card_transactions", args=[self.second_card.pk]))
        self.assertEqual({row.pk: row.category_label for row in response.context["page"]}[second.pk], "Dining")

    def test_category_rules_are_private_and_cannot_reclassify_card_payments(self):
        mine = self.statement.transactions.first()
        other = self.other_card.statements.get().transactions.first()
        url = reverse("wallet:transaction_category", args=[mine.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(reverse("wallet:transaction_category", args=[other.pk]), {"category": "Dining"}).status_code, 404)
        self.assertEqual(self.client.post(url, {"category": "invalid"}).status_code, 400)
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.client.post(url, {"category": "Travel"}, HTTP_ACCEPT="application/json")
        self.client.force_login(self.other)
        response = self.client.get(reverse("wallet:card_transactions", args=[self.other_card.pk]))
        self.assertEqual(list(response.context["page"])[0].category_label, "Other")
        self.client.force_login(self.owner)
        mine.kind = "payment"
        mine.amount = Decimal("-1.00")
        mine.save()
        self.assertEqual(self.client.post(url, {"category": "Shopping"}).status_code, 400)

    def test_category_updates_require_csrf_and_never_redirect_off_site(self):
        row = self.statement.transactions.first()
        url = reverse("wallet:transaction_category", args=[row.pk])
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(url, {"category": "Dining"}).status_code, 403)
        self.assertRedirects(self.client.post(url, {"category": "Dining", "return_to": "https://example.org/"}), reverse("wallet:transactions"))
        self.client.logout()
        self.assertEqual(self.client.post(url, {"category": "Dining"}).status_code, 302)

    def test_card_identity_orders_bank_name_digits_then_network(self):
        self.card.last_four = "1234"
        self.card.network = "mastercard"
        self.card.save()
        response = self.client.get(reverse("wallet:dashboard"))
        html = response.content.decode()
        bank = html.index('/static/brands/chase.svg')
        name = html.index('Primary card', bank)
        digits = html.index('•••• 1234', name)
        network = html.index('/static/brands/mastercard.svg', digits)
        self.assertLess(bank, digits)
        self.assertLess(digits, network)
