from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import Card, Statement
from .statement_schedule import next_statement_closing


class StatementScheduleTests(SimpleTestCase):
    def test_no_history(self):
        self.assertIsNone(next_statement_closing([], date(2026, 12, 13)))

    def test_next_month_and_year_rollover(self):
        self.assertEqual(next_statement_closing([date(2026, 12, 5), date(2026, 11, 5)], date(2026, 12, 13)), date(2027, 1, 5))

    def test_closing_today_is_expected_unless_already_saved(self):
        today = date(2026, 12, 13)
        self.assertEqual(next_statement_closing([date(2026, 11, 13)], today), today)
        self.assertEqual(next_statement_closing([today], today), date(2027, 1, 13))

    def test_stale_history_advances_to_current_month(self):
        self.assertEqual(next_statement_closing([date(2025, 6, 17)], date(2026, 12, 13)), date(2026, 12, 17))

    def test_short_months_do_not_change_the_inferred_day(self):
        self.assertEqual(next_statement_closing([date(2026, 2, 28), date(2026, 1, 31)], date(2026, 3, 1)), date(2026, 3, 31))
        self.assertEqual(next_statement_closing([date(2024, 1, 31)], date(2024, 2, 1)), date(2024, 2, 29))
        self.assertEqual(next_statement_closing([date(2026, 2, 28), date(2026, 1, 30)], date(2026, 3, 1)), date(2026, 3, 30))

    def test_small_variations_use_the_predominant_recent_day(self):
        self.assertEqual(next_statement_closing([date(2026, 10, 5), date(2026, 11, 5), date(2026, 12, 6)], date(2026, 12, 13)), date(2027, 1, 5))


class WalletClosingDateTests(TestCase):
    @patch("wallet.views.timezone.localdate", return_value=date(2026, 12, 13))
    def test_dates_use_owned_confirmed_statements_and_missing_history_is_clear(self, today):
        owner = get_user_model().objects.create_user("closing-owner")
        other = get_user_model().objects.create_user("closing-other")
        card = Card.objects.create(owner=owner, issuer="chase", name="Sample card")
        Card.objects.create(owner=owner, issuer="chase", name="No statements")
        unrelated = Card.objects.create(owner=other, issuer="chase", name="Unrelated card")
        for item, day in [(card, 5), (unrelated, 28)]:
            for month in range(1, 13):
                Statement.objects.create(card=item, fingerprint=f"{item.pk}-{month}", period_start=date(2026, month, 1), period_end=date(2026, month, day), parser_version="test")
        self.client.force_login(owner)
        response = self.client.get(reverse("wallet:dashboard"))
        cards = {item.pk: item for item in response.context["cards"]}
        self.assertEqual(cards[card.pk].next_statement_closing_on, date(2027, 1, 5))
        self.assertEqual(len(cards[card.pk].recent_statements), 6)
        self.assertContains(response, "Jan 5, 2027")
        self.assertContains(response, "Awaiting statement")
        self.assertNotContains(response, 'class="card-top"')
        self.assertNotContains(response, "Unrelated card")
