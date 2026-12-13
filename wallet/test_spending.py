from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from .spending import merchant_key, merchant_name, resolved_category, spending_category, spending_summary


class SpendingTests(SimpleTestCase):
    def test_merchant_identity_ignores_known_dynamic_references_but_keeps_unrelated_merchants_separate(self):
        self.assertEqual(merchant_key("AMAZON MKTPL*AB12345 Amzn.com/bill WA"), merchant_key("AMAZON MKTPL*CD67890 Amzn.com/bill WA"))
        self.assertEqual(merchant_key("LYFT *STANDARD 05-31 LYFT.COM CA"), merchant_key("LYFT *RIDE 06-01 LYFT.COM CA"))
        self.assertEqual(merchant_key("  TST* LOCAL CAFE  123-456-7890 CA "), merchant_key("tst* local cafe 987-654-3210 ca"))
        self.assertNotEqual(merchant_key("TST* LOCAL CAFE CA"), merchant_key("TST* DIFFERENT CAFE CA"))
        self.assertNotEqual(merchant_key("UBER EATS"), merchant_key("UBER TRIP"))

    def test_manual_category_affects_summary_and_refunds_but_not_payment_exclusion(self):
        overrides = {merchant_key("AMAZON"): "Education & books"}
        self.assertEqual(resolved_category("AMAZON MKTPL*ABC", "purchase", overrides), "Education & books")
        self.assertEqual(resolved_category("AMAZON", "payment", overrides), "Card payment")
        rows = [
            {"transaction_date": date(2026, 1, 1), "description": "AMAZON MKTPL*ABC", "kind": "purchase", "amount": Decimal("20.00")},
            {"transaction_date": date(2026, 1, 2), "description": "AMAZON MKTPLACE PMTS", "kind": "credit", "amount": Decimal("-5.00")},
        ]
        result = spending_summary(rows, overrides=overrides)
        self.assertEqual(result["categories"], [{"name": "Education & books", "amount": Decimal("15.00")}])
    def test_card_payments_excluded_refunds_reduce_spending_and_empty_months_count(self):
        rows = [
            {"transaction_date": date(2026, 1, 1), "description": "SPECTRUM", "kind": "purchase", "amount": Decimal("100.00")},
            {"transaction_date": date(2026, 1, 2), "description": "Payment Thank You", "kind": "payment", "amount": Decimal("-2655.48")},
            {"transaction_date": date(2026, 3, 1), "description": "SPECTRUM", "kind": "credit", "amount": Decimal("-10.00")},
        ]
        result = spending_summary(rows)
        self.assertEqual(result["total"], Decimal("90.00"))
        self.assertEqual(result["average"], Decimal("30.00"))
        self.assertEqual(result["months"], 3)
        self.assertEqual(result["categories"], [{"name": "Phone & internet", "amount": Decimal("90.00")}])

    def test_empty_and_payment_only_data(self):
        self.assertEqual(spending_summary([])["months"], 0)
        result = spending_summary([{"transaction_date": date(2026, 1, 1), "description": "Payment Thank You", "kind": "payment", "amount": Decimal("-100.00")}])
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["categories"], [])

    def test_merchant_categories_and_explicit_fee_types(self):
        for description, kind, expected in [
            ("ATT*BILL PAYMENT", "purchase", "Phone & internet"),
            ("TMOBILE*AUTO PAY", "purchase", "Phone & internet"),
            ("APPLE.COM/BILL", "purchase", "Digital & subscriptions"),
            ("WHIRLPOOL APPLIANCES", "purchase", "Shopping"),
            ("ANNUAL MEMBERSHIP FEE", "fee", "Card fees"),
            ("CHARGE", "interest", "Interest"),
            ("Unknown merchant", "purchase", "Other"),
        ]:
            with self.subTest(description=description):
                self.assertEqual(spending_category(description, kind), expected)
