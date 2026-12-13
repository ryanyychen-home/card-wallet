from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Card


class DemoTabsTests(TestCase):
    def test_every_public_tab_has_sample_content_without_database_queries(self):
        expected = {
            "wallet": "Your sample cards", "transactions": "Harbor Cafe",
            "benefits": "Capital One Travel credit", "statements": "Saved sample statements",
            "upload": "demo-december-statement.pdf", "review": "Review sample extraction",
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
            "tab": "transactions", "card": "1", "start_date": "2026-12-01", "end_date": "2026-12-31",
        })
        self.assertEqual(len(response.context["demo_rows"]), 2)
        self.assertEqual(str(response.context["demo_spending"]), "22.40")
        self.assertNotContains(response, "Seabreeze Hotel")
