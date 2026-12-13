from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Card


class DemoTabsTests(TestCase):
    def test_every_public_tab_has_sample_content_without_database_queries(self):
        expected = {
            "wallet": "Your sample cards", "transactions": "Juniper Kitchen",
            "benefits": "Monthly dining credit", "statements": "Saved sample statements",
            "upload": "demo-may-statement.pdf", "review": "Review sample extraction",
        }
        for tab, text in expected.items():
            with self.subTest(tab=tab), self.assertNumQueries(0):
                response = self.client.get(reverse("wallet:preview"), {"tab": tab})
                self.assertContains(response, text)
                self.assertContains(response, "fictional sample data")
            self.assertEqual(self.client.post(reverse("wallet:preview"), {"tab": tab}).status_code, 405)

    def test_signed_in_preview_does_not_expose_private_wallet(self):
        owner = get_user_model().objects.create_user("private-demo-owner")
        Card.objects.create(owner=owner, issuer="chase", name="Private secret card", last_four="9876")
        self.client.force_login(owner)
        for tab in ["wallet", "transactions", "benefits", "statements", "upload", "review"]:
            response = self.client.get(reverse("wallet:preview"), {"tab": tab})
            self.assertNotContains(response, "Private secret card")
            self.assertNotContains(response, "private-demo-owner")
            self.assertNotContains(response, "9876")

    def test_demo_filters_only_sample_transactions(self):
        response = self.client.get(reverse("wallet:preview"), {
            "tab": "transactions", "card": "1", "start_date": "2025-05-01", "end_date": "2025-05-31",
        })
        self.assertEqual(len(response.context["demo_rows"]), 3)
        self.assertEqual(str(response.context["demo_spending"]), "99.55")
        self.assertNotContains(response, "Lakeside Hotel")

    def test_demo_wallet_has_a_distinct_mix(self):
        response = self.client.get(reverse("wallet:preview"))
        cards = response.context["demo_cards"]
        self.assertEqual(len(cards), 4)
        self.assertEqual(len({card.issuer for card in cards}), 4)
        self.assertContains(response, "Double Cash")
        self.assertContains(response, "Discover it Cash Back")
