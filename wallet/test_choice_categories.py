from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .benefit_catalog import profile_for
from .choice_categories import CHOICE_COMPARISON_CATEGORIES
from .models import Card


class ChoiceCategoryTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("choice-owner")
        self.other = get_user_model().objects.create_user("choice-other")
        self.card = Card.objects.create(owner=self.owner, issuer="bofa", name="Customized Cash Rewards")
        self.url = reverse("wallet:choice_category", args=[self.card.pk])
        self.client.force_login(self.owner)

    def test_selection_persists_and_changes_comparison_without_contaminating_profiles(self):
        for choice, categories in CHOICE_COMPARISON_CATEGORIES.items():
            self.assertRedirects(self.client.post(self.url, {"choice_category": choice}), reverse("wallet:benefits"))
            self.card.refresh_from_db()
            self.assertEqual(self.card.choice_category, choice)
            rates = profile_for(self.card)["rates"]
            for category in categories:
                self.assertIn(category, [name for name, rate, detail in rates if rate == "3% cash back"])
        self.client.post(self.url, {"choice_category": "dining"})
        response = self.client.get(reverse("wallet:benefits"))
        dining = next(c for c in response.context["category_comparisons"] if c["name"] == "Dining")
        self.assertEqual(dining["winner"]["percentage_label"], "3")
        self.assertNotContains(response, "≈")
        another = Card(owner=self.owner, issuer="bofa", name="Customized Cash")
        self.assertFalse(any(rate == "3% cash back" for _, rate, _ in profile_for(another)["rates"]))

    def test_ownership_validation_authentication_and_csrf(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.post(self.url, {"choice_category": "invalid"}).status_code, 400)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)
        self.assertEqual(csrf_client.post(self.url, {"choice_category": "dining"}).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url, {"choice_category": "dining"}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"choice_category": "dining"}).status_code, 302)
        self.card.refresh_from_db()
        self.assertEqual(self.card.choice_category, "")
