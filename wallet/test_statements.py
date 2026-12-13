from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from .imports import make_draft
from .models import Card, Statement, StatementDraft, Transaction
from .pdf import parse_pdf
from .statement_parser import StatementParseError, extract_statement_period, parse_statement, extract_card_identity, card_identity_warnings


# Synthetic examples only: no personal statement fixtures in this repository.
SAMPLES = {
    "bofa": """Bank of America
November 3, 2026 - December 2, 2026
Payment Due Date December 27, 2026
Previous Balance $100.00
New Balance Total $149.00
Payments and Other Credits
11/10 11/11 ONLINE PAYMENT 12345678901234567890123 -100.00
Purchases and Adjustments
11/15 11/16 CORNER MARKET 12345678901234567890123 54.00
Fees
12/01 12/02 ANNUAL FEE 12345678901234567890123 95.00
""",
    "chase": """Chase
Opening/Closing Date 11/03/26 - 12/02/26
Payment Due Date 12/27/26
Previous Balance $100.00
New Balance $149.00
PAYMENTS AND OTHER CREDITS
11/10 Payment Thank You - Web -100.00
PURCHASES
11/15 CORNER MARKET 54.00
FEES CHARGED
12/01 ANNUAL MEMBERSHIP FEE 95.00
""",
    "capital_one": """Capital One
Billing Cycle Nov 3, 2026 - Dec 2, 2026
Payment Due Date Dec 27, 2026
Previous Balance $100.00
New Balance $149.00
Payments, Credits and Adjustments
Nov 10 Nov 11 CAPITAL ONE ONLINE PYMT - $100.00
Transactions
Nov 15 Nov 16 CORNER MARKET $54.00
Fees
Dec 1 Dec 2 ANNUAL FEE $95.00
""",
}


def sample_pdf(text):
    buffer = BytesIO()
    canvas = Canvas(buffer, invariant=1)
    text_object = canvas.beginText(36, 800)
    text_object.setFont("Helvetica", 10)
    for line in text.splitlines():
        if line == "[NEW PAGE]":
            canvas.drawText(text_object)
            canvas.showPage()
            text_object = canvas.beginText(36, 800)
            text_object.setFont("Helvetica", 10)
        else:
            text_object.textLine(line)
    canvas.drawText(text_object)
    canvas.save()
    return buffer.getvalue()


def encrypted_pdf(text, password="", algorithm="AES-256"):
    writer = PdfWriter(clone_from=BytesIO(sample_pdf(text)))
    writer.encrypt(password, owner_password="synthetic-owner-password", algorithm=algorithm)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class ParserTests(SimpleTestCase):
    def test_chase_currency_notes_are_not_unreadable_transactions(self):
        pages = ["""Chase
Opening/Closing Date 12/27/25 - 01/26/26
ACCOUNT ACTIVITY
PURCHASE
12/28 OVERSEAS SHOP 10.00
12/28 WON
14,000 X 0.000714286 (EXCHG RATE)
12/29 OVERSEAS SHOP TWO 5.00
12/29 YEN
""", """Example cardholder Page 3 of 4 Statement Date: 01/26/26
ACCOUNT ACTIVITY (CONTINUED)
700 X 0.007142857 (EXCHG RATE)
01/02 OVERSEAS SHOP THREE 3.00
01/02 NEW TAIWAN DOLLAR
100 X 0.030000000 (EXCHG RATE)
2026 Totals Year-to-Date
"""]
        result = parse_statement(pages, "chase")
        self.assertEqual([r["amount"] for r in result["rows"]], ["10.00", "5.00", "3.00"])
        self.assertEqual(result["warnings"], [])

    def test_chase_currency_named_merchant_with_wrapped_usd_is_preserved(self):
        result = parse_statement(["Chase\nOpening/Closing Date 11/03/26 - 12/02/26\nACCOUNT ACTIVITY\nPURCHASE\n11/15 WON\n$20.00\n11/16 UNKNOWN MERCHANT\n2026 Totals Year-to-Date"], "chase")
        self.assertEqual(result["rows"][0]["description"], "WON")
        self.assertEqual(result["rows"][0]["amount"], "20.00")
        self.assertTrue(any("could not be read" in w for w in result["warnings"]))

    def test_bofa_short_reference_columns_payments_and_interest(self):
        pages = ["""Bank of America
Account # XXXX XXXX XXXX 1234
December 25 - January 24, 2026
Statement Closing Date 01/24/2026
Payment Due Date 02/21/2026
Previous Balance $40.00
New Balance Total $52.50
Transactions
Transaction Posting Description Reference Account
Date Date Number Number Amount Total
Payments and Other Credits
12/26     12/27     PAYMENT - THANK YOU     0123     1234     -20.00
01/02     01/03     ONLINE/MOBILE PAYMENT CONF#example     4567     1234     -10.00
01/03     01/04     STORE REFUND CA     7890     1234     -5.00
Purchases and Adjustments
01/04     01/05     STORE #9876 CITY CA     0012     1234     45.00
Interest Charged
01/24     01/24     INTEREST CHARGED ON PURCHASES     2.50
01/24     01/24     INTEREST CHARGED ON BALANCE TRANSFERS     0.00
""", """Transactions Continued
Interest Charged
01/24     01/24     INTEREST CHARGED ON BANK CASH ADVANCES     0.00
TOTAL INTEREST CHARGED FOR THIS PERIOD $2.50
"""]
        result = parse_statement(pages, "bofa")
        self.assertEqual(len(result["rows"]), 5)
        self.assertEqual([row["kind"] for row in result["rows"]], ["payment", "payment", "credit", "purchase", "interest"])
        self.assertEqual([row["description"] for row in result["rows"]], ["PAYMENT - THANK YOU", "ONLINE/MOBILE PAYMENT CONF#example", "STORE REFUND CA", "STORE #9876 CITY CA", "INTEREST CHARGED ON PURCHASES"])
        self.assertEqual(result["rows"][0]["transaction_date"], "2025-12-26")
        self.assertEqual(result["period_start"], "2025-12-25")
        self.assertEqual(result["rows"][-1]["amount"], "2.50")
        self.assertEqual(result["warnings"], [])

    def test_bofa_does_not_strip_merchant_numbers_without_column_spacing(self):
        result = parse_statement(["Bank of America\nStatement Closing Date 12/02/2026\nPurchases\n11/15 11/16 SHOP 1234 5678 10.00"], "bofa")
        self.assertEqual(result["rows"][0]["description"], "SHOP 1234 5678")

    def test_amazon_visa_activity_excludes_order_numbers_and_points_redemptions(self):
        text = """Chase
YOUR AMAZON VISA POINTS
Account Number: XXXX XXXX XXXX 1234
Opening/Closing Date 11/04/25 - 12/03/25
Previous Balance $0.00
New Balance $14.01
ACCOUNT ACTIVITY
PAYMENTS AND OTHER CREDITS
11/11 Payment Thank You - Web -5.00
11/12 AMAZON REFUND Amzn.com/bill WA -0.99
PURCHASE
11/10 AMAZON MKTPL*EXAMPLE Amzn.com/bill WA 20.00
Order Number 123-1234567-1234567
2025 Totals Year-to-Date
Total fees charged in 2025 $0.00
INTEREST CHARGES
PURCHASES
SHOP WITH POINTS ACTIVITY
PURCHASES AND REDEMPTIONS
11/10 AMAZON MARKETPLACE AMZN.COM/BILLWA 3.58 358
"""
        result = parse_statement([text], "chase")
        self.assertEqual([row["amount"] for row in result["rows"]], ["-5.00", "-0.99", "20.00"])
        self.assertEqual([row["kind"] for row in result["rows"]], ["payment", "credit", "purchase"])
        self.assertEqual(result["rows"][-1]["description"], "AMAZON MKTPL*EXAMPLE Amzn.com/bill WA")
        self.assertEqual(result["card_identity"]["products"], ["amazon_prime"])
        self.assertEqual(result["warnings"], [])

    def test_capital_one_two_column_summary_and_continued_activity(self):
        pages = ["""Capital One
Venture X Card | Visa Infinite ending in 1234
Jan 02, 2026 - Jan 19, 2026 | 18 days in Billing Cycle
Payment Due Date                 Previous Balance $0.00
Feb 13, 2026                     Payments $0.00
New Balance Minimum Payment Due
$425.00     $25.00
New Balance = $425.00
Payment Due Date: Feb 13, 2026 Account ending in 1234
""", """Transactions
EXAMPLE USER #1234: Payments, Credits and Adjustments
Trans Date Post Date Description Amount
Jan 10 Jan 11 CAPITAL ONE MOBILE PYMT - $20.00
Jan 11 Jan 12 MERCHANT REFUND - $5.00
EXAMPLE USER #1234: Transactions
Trans Date Post Date Description Amount
Jan 5 Jan 6 CORNER SHOP $35.00
""", """Transactions (Continued)
Trans Date Post Date Description Amount
Jan 12 Jan 13 SECOND SHOP $.99
Jan 13 Jan 14 THIRD SHOP $19.01
Total Transactions for This Period $55.00
Fees
Trans Date Post Date Description Amount
Jan 5 Jan 5 CAPITAL ONE MEMBER FEE $395.00
Total Fees for This Period $395.00
Interest Charged
Interest Charge on Purchases $0.00
Total Interest for This Period $0.00
Totals Year-to-Date
Total Fees charged $395.00
"""]
        result = parse_statement(pages, "capital_one")
        self.assertEqual(len(result["rows"]), 6)
        self.assertEqual([row["kind"] for row in result["rows"]], ["payment", "credit", "purchase", "purchase", "purchase", "fee"])
        self.assertEqual([row["amount"] for row in result["rows"]], ["-20.00", "-5.00", "35.00", "0.99", "19.01", "395.00"])
        self.assertEqual(result["closing_balance"], "425.00")
        self.assertEqual(result["due_date"], "2026-02-13")
        self.assertEqual(result["period_end"], "2026-01-19")
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["rows"][-1]["source_page"], 3)
        self.assertEqual(result["card_identity"]["last_fours"], ["1234"])

    def test_card_identity_uses_account_labels_and_keeps_only_last_four(self):
        identity = extract_card_identity("Account Number: XXXX XXXX XXXX 1357\nSapphire Preferred\n11/01 MERCHANT 9999 3.00\nAccount number: 1234 5678 9012 1357")
        self.assertEqual(identity, {"last_fours": ["1357"], "products": ["sapphire_preferred"]})
        for label in ["Account ending in", "Card ending in", "Account #", "Account No."]:
            self.assertEqual(extract_card_identity(f"{label} 1234")["last_fours"], ["1234"])
        self.assertEqual(extract_card_identity("11/01 MERCHANT 9999 3.00")["last_fours"], [])

    def test_card_identity_compares_known_products_and_numbers(self):
        from types import SimpleNamespace
        card = SimpleNamespace(name="Sapphire Preferred", last_four="2468")
        self.assertEqual(len(card_identity_warnings({"card_identity": extract_card_identity("Freedom Unlimited\nAccount Number: XXXX 1357")}, card)), 2)
        self.assertEqual(card_identity_warnings({"card_identity": extract_card_identity("Sapphire Preferred\nAccount Number: XXXX 2468")}, card), [])
        self.assertEqual(card_identity_warnings({}, card), [])

    def test_printed_amount_sign_never_changes_based_on_merchant_payment_words(self):
        text = """Chase
Opening/Closing Date 10/06/26 - 11/05/26
ACCOUNT ACTIVITY
PAYMENTS AND OTHER CREDITS
10/07 Payment Thank You-Mobile -100.00
10/08 REFUND FROM SHOP -5.00
PURCHASE
10/10 ATT*BILL PAYMENT 35.18
10/11 TMOBILE*AUTO PAY 71.09
10/12 PAYMENT PROCESSOR MERCHANT 20.00
10/13 CASH BACK LABEL IN MERCHANT NAME 8.00
2026 Totals Year-to-Date
"""
        result = parse_statement([text], "chase")
        self.assertEqual([Decimal(row["amount"]) for row in result["rows"]], [Decimal("-100.00"), Decimal("-5.00"), Decimal("35.18"), Decimal("71.09"), Decimal("20.00"), Decimal("8.00")])
        self.assertEqual([row["kind"] for row in result["rows"]], ["payment", "credit", "purchase", "purchase", "purchase", "purchase"])
    def test_chase_sub_dollar_amounts_and_nontransaction_tables(self):
        pages = [
            "Chase\nOpening/Closing Date 10/06/26 - 11/05/26\nPrevious Balance $10.00\nNew Balance $.99\n10/20 SUMMARY ONLY 555.00",
            """ACCOUNT ACTIVITY
Date of
Transaction Merchant Name or Transaction Description $ Amount
PAYMENTS AND OTHER CREDITS
10/07 Payment Thank You-Mobile -10.00
PURCHASE
10/27 SYNTHETIC DIGITAL SERVICE .99
2026 Totals Year-to-Date
Total fees charged in 2026 $0.00
INTEREST CHARGES
PURCHASES
10/29 NOT A PURCHASE 50.00
SHOP WITH POINTS ACTIVITY
10/30 REWARDS REDEMPTION 3.58 358
""",
        ]
        result = parse_statement(pages, "chase")
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][1]["amount"], "0.99")
        self.assertEqual(result["closing_balance"], "0.99")
        self.assertEqual(result["warnings"], [])
        from .imports import reconcile
        self.assertTrue(reconcile(result, result["rows"])["matches"])

    def test_chase_continued_activity_preserves_pages_and_decimal_credits(self):
        pages = [
            "Chase\nOpening/Closing Date 10/06/26 - 11/05/26\nACCOUNT ACTIVITY\nPURCHASE\n10/27 SAMPLE SHOP .46\nSYNTHETIC NAME Page 1 of 2 Statement Date: 11/05/26",
            """ACCOUNT ACTIVITY (CONTINUED)
10/28 SAMPLE SHOP TWO $.99
10/29 REFUND -.23
10/30 REFUND TWO .12 CR
10/31 REFUND THREE (.11)
2026 Totals Year-to-Date
INTEREST CHARGES
""",
        ]
        result = parse_statement(pages, "chase")
        self.assertEqual([Decimal(row["amount"]) for row in result["rows"]], [Decimal(".46"), Decimal(".99"), Decimal("-.23"), Decimal("-.12"), Decimal("-.11")])
        self.assertEqual([row["source_page"] for row in result["rows"]], [1, 2, 2, 2, 2])
        self.assertEqual(result["warnings"], [])

    def test_closing_date_formats_are_extracted_without_a_hint(self):
        for header, start, end in [
            ("Opening / Closing Date:\n11/03/26 - 12/02/26", "2026-11-03", "2026-12-02"),
            ("Billing Cycle\nNov. 3, 2026 – Dec. 2, 2026", "2026-11-03", "2026-12-02"),
            ("Statement Period: 2026-11-03 through 2026-12-02", "2026-11-03", "2026-12-02"),
            ("November 3 to December 2, 2026", "2026-11-03", "2026-12-02"),
            ("Statement Closing Date:\n12/02/2026\nPayment Due Date: 12/27/2026", "2026-11-02", "2026-12-02"),
        ]:
            with self.subTest(header=header):
                result = extract_statement_period(header)
                self.assertEqual(result[:3], (date.fromisoformat(start), date.fromisoformat(end), "statement"))

    def test_statement_period_takes_priority_over_promotional_range_and_manual_hint(self):
        header = "Promotion: 01/01/2026 - 01/31/2026\nPayment Due Date: 12/27/2026\nOpening/Closing Date: 11/03/26 - 12/02/26"
        start, end, source, _ = extract_statement_period(header, date(2025, 1, 1))
        self.assertEqual((start, end, source), (date(2026, 11, 3), date(2026, 12, 2), "statement"))

    def test_due_date_is_never_used_as_closing_date(self):
        with self.assertRaisesMessage(StatementParseError, "closing date"):
            extract_statement_period("Payment Due Date: 12/27/2026")

    def test_all_three_banks_through_actual_pdf_extraction(self):
        for issuer, text in SAMPLES.items():
            with self.subTest(issuer=issuer):
                result = parse_pdf(sample_pdf(text), issuer)
                self.assertEqual(result["period_start"], "2026-11-03")
                self.assertEqual(result["period_end"], "2026-12-02")
                self.assertEqual(result["due_date"], "2026-12-27")
                self.assertEqual([Decimal(row["amount"]) for row in result["rows"]], [Decimal("-100"), Decimal("54"), Decimal("95")])
                self.assertEqual(result["rows"][1]["description"], "CORNER MARKET")
                self.assertEqual(result["rows"][2]["kind"], "fee")
                self.assertEqual(result["closing_balance"], "149.00")

    def test_new_year_rollover_and_leap_day(self):
        result = parse_statement(["Chase\nOpening/Closing Date 12/15/26 - 01/14/27\nPURCHASES\n12/31 SHOP 5.00\n01/02 SHOP TWO 8.00"], "chase")
        self.assertEqual([row["transaction_date"] for row in result["rows"]], ["2026-12-31", "2027-01-02"])
        result = parse_statement(["Chase\nOpening/Closing Date 02/15/24 - 03/14/24\nPURCHASES\n02/29 LEAP SHOP 5.00"], "chase")
        self.assertEqual(result["rows"][0]["transaction_date"], "2024-02-29")

    def test_credit_notations_and_wrapped_amounts(self):
        text = SAMPLES["chase"] + "\nPURCHASES\n11/20 REFUND SHOP 15.00 CR\n11/21 REFUND TWO (8.00)\n11/22 WRAPPED MERCHANT\n$20.00\n11/23 UNREADABLE MERCHANT\n"
        result = parse_statement([text], "chase")
        self.assertEqual([Decimal(row["amount"]) for row in result["rows"]][-3:], [Decimal("-15"), Decimal("-8"), Decimal("20")])
        self.assertTrue(any("could not be read" in warning for warning in result["warnings"]))

    def test_closing_date_hint_without_using_current_year(self):
        text = "Chase Statement\nPURCHASES\n11/15 SAMPLE SHOP 10.00\nAdditional statement information for this account."
        with self.assertRaisesMessage(StatementParseError, "closing date"):
            parse_statement([text], "chase")
        result = parse_statement([text], "chase", date(2024, 12, 2))
        self.assertEqual(result["rows"][0]["transaction_date"], "2024-11-15")
        self.assertTrue(result["warnings"])

    def test_wrong_bank_and_no_transactions_are_rejected(self):
        with self.assertRaisesMessage(StatementParseError, "does not match"):
            parse_statement([SAMPLES["chase"]], "bofa")
        with self.assertRaisesMessage(StatementParseError, "No transactions"):
            parse_statement(["Chase\n" + "Statement information. " * 6 + "\nClosing Date 12/02/2026"], "chase")

    def test_blank_encrypted_malformed_and_oversize_pdfs(self):
        buffer = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=600, height=800)
        writer.write(buffer)
        with self.assertRaisesMessage(StatementParseError, "no usable text"):
            parse_pdf(buffer.getvalue(), "chase")
        writer = PdfWriter()
        writer.append(PdfReader(BytesIO(sample_pdf(SAMPLES["chase"]))))
        writer.encrypt("secret")
        buffer = BytesIO()
        writer.write(buffer)
        with self.assertRaisesMessage(StatementParseError, "opening password"):
            parse_pdf(buffer.getvalue(), "chase")
        for data in [b"not a PDF", b"%PDF-malformed", b"%PDF-" + b"x" * (10 * 1024 * 1024)]:
            with self.subTest(length=len(data)), self.assertRaises(StatementParseError):
                parse_pdf(data, "chase")

    def test_page_limit_and_timeout(self):
        buffer = BytesIO()
        writer = PdfWriter()
        for _ in range(51):
            writer.add_blank_page(width=600, height=800)
        writer.write(buffer)
        with self.assertRaisesMessage(StatementParseError, "50 pages"):
            parse_pdf(buffer.getvalue(), "chase")
        import subprocess
        with patch("wallet.pdf.subprocess.run", side_effect=subprocess.TimeoutExpired("worker", 25)):
            with self.assertRaisesMessage(StatementParseError, "safely"):
                parse_pdf(b"%PDF-sample", "chase")

    def test_encrypted_files_with_empty_open_password_work_automatically(self):
        for algorithm in ["AES-128", "AES-256", "RC4-128"]:
            with self.subTest(algorithm=algorithm):
                pdf = encrypted_pdf(SAMPLES["chase"], algorithm=algorithm)
                self.assertTrue(PdfReader(BytesIO(pdf)).is_encrypted)
                result = parse_pdf(pdf, "chase")
                self.assertEqual(len(result["rows"]), 3)

    def test_passwords_unlock_aes_and_rc4_without_altering_statement_data(self):
        for algorithm in ["AES-128", "AES-256", "RC4-128"]:
            with self.subTest(algorithm=algorithm):
                pdf = encrypted_pdf(SAMPLES["chase"], password=" synthetic PDF secret ", algorithm=algorithm)
                with self.assertRaisesMessage(StatementParseError, "opening password"):
                    parse_pdf(pdf, "chase")
                with self.assertRaisesMessage(StatementParseError, "incorrect"):
                    parse_pdf(pdf, "chase", password="wrong")
                result = parse_pdf(pdf, "chase", password=" synthetic PDF secret ")
                self.assertEqual(result["period_end"], "2026-12-02")
                self.assertEqual(len(result["rows"]), 3)

    def test_unencrypted_file_ignores_optional_password(self):
        result = parse_pdf(sample_pdf(SAMPLES["chase"]), "chase", password="not needed")
        self.assertEqual(len(result["rows"]), 3)


class ImportTests(TestCase):
    def test_saved_statements_filter_by_owned_card_and_default_to_all(self):
        another = Card.objects.create(owner=self.owner, name="Second owned card", issuer="chase")
        for index, card in enumerate([self.card, another, self.other_card]):
            Statement.objects.create(card=card, fingerprint=str(index)*64, parser_version="test",
                                     period_start=date(2026, 1, 1), period_end=date(2026, 1, 31))
        url = reverse("wallet:statements")
        response = self.client.get(url)
        self.assertEqual({s.card_id for s in response.context["statements"]}, {self.card.pk, another.pk})
        self.assertContains(response, 'id="statement-filters"')
        self.assertContains(response, "All cards")
        self.assertNotIn(self.other_card, list(response.context["cards"]))
        response = self.client.get(url, {"card": another.pk})
        self.assertEqual([s.card_id for s in response.context["statements"]], [another.pk])
        self.assertEqual(response.context["card"], another)
        for invalid in [str(self.other_card.pk), "abc", "9"*100, "-1"]:
            self.assertEqual(self.client.get(url, {"card": invalid}).status_code, 404)

    def test_saved_statement_filter_leaves_pending_queue_visible(self):
        draft = self.draft()
        empty_card = Card.objects.create(owner=self.owner, name="Empty card", issuer="chase")
        response = self.client.get(reverse("wallet:statements"), {"card": empty_card.pk})
        self.assertContains(response, "No saved statements for this card.")
        self.assertIn(draft, response.context["drafts"])

    def test_capital_one_member_fee_forecast_after_confirmation(self):
        self.card.issuer = "capital_one"
        self.card.annual_fee = Decimal("395.00")
        self.card.save()
        self.upload(SAMPLES["capital_one"].replace("ANNUAL FEE $95.00", "CAPITAL ONE MEMBER FEE $395.00"))
        draft = StatementDraft.objects.get(card=self.card)
        self.card.refresh_from_db()
        self.assertIsNone(self.card.next_annual_fee_on)
        self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        self.card.refresh_from_db()
        self.assertEqual(self.card.next_annual_fee_on, date(2027, 12, 2))

    def test_identity_mismatch_requires_individual_acknowledgment(self):
        self.card.name = "Sapphire Preferred"
        self.card.last_four = "2468"
        self.card.save()
        self.upload(SAMPLES["chase"] + "\nFreedom Unlimited\nAccount Number: XXXX XXXX XXXX 1357")
        draft = StatementDraft.objects.get(card=self.card)
        url = reverse("wallet:statement_review", args=[draft.pk])
        self.assertContains(self.client.get(url), "Selected card may not match")
        self.assertContains(self.client.get(reverse("wallet:statements")), "Individual confirmation required")
        response = self.client.post(url, self.review_data(draft))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Statement.objects.exists())
        payload = self.review_data(draft)
        payload["identity_confirmed"] = "on"
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.assertEqual(Statement.objects.count(), 1)

    def test_bulk_save_skips_card_mismatch_even_with_forged_acknowledgment(self):
        self.card.last_four = "2468"
        self.card.save()
        self.upload(SAMPLES["chase"] + "\nAccount Number: XXXX 1357")
        url = reverse("wallet:statement_confirm_all")
        response = self.client.get(url)
        self.assertContains(response, "Card mismatch")
        self.client.post(url, {"selection": response.context["selection"], "confirm": "yes", "identity_confirmed": "on"})
        self.assertFalse(Statement.objects.exists())
        self.assertEqual(StatementDraft.objects.count(), 1)

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("importer", password="Import-test-password-378!")
        cls.other = get_user_model().objects.create_user("other")
        cls.card = Card.objects.create(owner=cls.owner, name="My Chase", issuer="chase")
        cls.other_card = Card.objects.create(owner=cls.other, name="Private Other Card", issuer="chase")

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.settings_override = override_settings(
            PRIVATE_UPLOAD_ROOT=Path(self.temp.name),
            STORAGES={
                "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                "statements": {"BACKEND": "wallet.storage.PrivateStatementStorage"},
            },
        )
        self.settings_override.enable()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.settings_override.disable)
        self.client.force_login(self.owner)

    def upload(self, text=None, card=None):
        return self.client.post(reverse("wallet:statement_upload"), {
            "card": (card or self.card).pk,
            "pdf": SimpleUploadedFile("personal-name.pdf", sample_pdf(text or SAMPLES["chase"]), content_type="application/pdf"),
        })

    def draft(self):
        self.upload()
        return StatementDraft.objects.get(card=self.card)

    def review_data(self, draft):
        data = {key: value or "" for key, value in draft.extracted.items() if key not in {"rows", "warnings", "parser_version"}}
        data.update({"reviewed": "on", "tx-TOTAL_FORMS": len(draft.extracted["rows"]), "tx-INITIAL_FORMS": len(draft.extracted["rows"]), "tx-MAX_NUM_FORMS": "500"})
        for index, row in enumerate(draft.extracted["rows"]):
            data.update({f"tx-{index}-{key}": value for key, value in row.items() if key != "source_page"})
        return data

    def test_upload_preview_saves_nothing_until_confirm_and_deletes_pdf(self):
        response = self.upload()
        draft = StatementDraft.objects.get()
        path = Path(draft.pdf.path)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(path.exists())
        self.assertNotIn("personal-name", path.name)
        self.assertEqual(Statement.objects.count(), 0)
        self.assertEqual(Transaction.objects.count(), 0)
        preview = self.client.get(response.url)
        self.assertContains(preview, "CORNER MARKET")
        self.assertIn("no-store", preview.headers["Cache-Control"])
        data = self.review_data(draft)
        data["tx-1-description"] = "Edited market"
        response = self.client.post(response.url, data)
        statement = Statement.objects.get()
        self.assertRedirects(response, reverse("wallet:statements"))
        self.assertEqual(statement.transactions.count(), 3)
        self.assertEqual(statement.transactions.get(amount=54).description, "Edited market")
        self.assertEqual(statement.transactions.get(amount=54).original_description, "CORNER MARKET")
        self.assertFalse(path.exists())
        self.assertFalse(StatementDraft.objects.exists())

    def test_password_protected_upload_and_saved_records_do_not_retain_password(self):
        password = "local-only-test-password"
        data = encrypted_pdf(SAMPLES["chase"], password=password)
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk, "pdf_password": password,
            "pdf": SimpleUploadedFile("locked.pdf", data),
        })
        self.assertEqual(response.status_code, 302)
        draft = StatementDraft.objects.get()
        self.assertNotIn(password, str(draft.extracted))
        with draft.pdf.open("rb") as stored:
            self.assertEqual(stored.read(), data)
        preview = self.client.get(response.url)
        self.assertNotContains(preview, password)
        path = Path(draft.pdf.path)
        self.client.post(response.url, self.review_data(draft))
        self.assertFalse(path.exists())
        self.assertEqual(Transaction.objects.count(), 3)
        self.assertNotIn(password, str(list(Statement.objects.values())))
        self.assertNotIn(password, str(list(Transaction.objects.values())))

    def test_wrong_or_missing_password_leaves_no_file_or_draft_and_is_not_echoed(self):
        data = encrypted_pdf(SAMPLES["chase"], password="correct secret")
        for password, message in [("", "opening password"), ("incorrect secret", "password is incorrect")]:
            with self.subTest(password_supplied=bool(password)):
                response = self.client.post(reverse("wallet:statement_upload"), {
                    "card": self.card.pk, "pdf_password": password,
                    "pdf": SimpleUploadedFile("locked.pdf", data),
                })
                self.assertContains(response, message)
                if password:
                    self.assertNotContains(response, password)
                self.assertFalse(StatementDraft.objects.exists())
                self.assertFalse(list(Path(self.temp.name).glob("*.pdf")))

    def test_batch_password_handles_unlocked_matching_and_different_passwords(self):
        password = "shared synthetic password"
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk, "pdf_password": password,
            "pdf": [
                SimpleUploadedFile("locked.pdf", encrypted_pdf(SAMPLES["chase"], password=password)),
                SimpleUploadedFile("unlocked.pdf", sample_pdf(SAMPLES["chase"].replace("/26", "/25"))),
                SimpleUploadedFile("different-password.pdf", encrypted_pdf(SAMPLES["chase"], password="different secret")),
            ],
        })
        self.assertEqual(response.context["ready_count"], 2)
        self.assertEqual(response.context["error_count"], 1)
        self.assertNotContains(response, password)
        self.assertNotContains(response, "different secret")
        self.assertEqual(StatementDraft.objects.count(), 2)

    def test_permission_encrypted_upload_needs_no_password(self):
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk, "pdf": SimpleUploadedFile("opens-normally.pdf", encrypted_pdf(SAMPLES["chase"])),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(StatementDraft.objects.count(), 1)

    def test_batch_upload_extracts_separate_dates_and_keeps_reviews_independent(self):
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk,
            "pdf": [
                SimpleUploadedFile("newer.pdf", sample_pdf(SAMPLES["chase"])),
                SimpleUploadedFile("older.pdf", sample_pdf(SAMPLES["chase"].replace("/26", "/25"))),
            ],
        })
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "wallet/statement_batch.html")
        self.assertEqual(response.context["ready_count"], 2)
        drafts = list(StatementDraft.objects.order_by("created_at"))
        self.assertEqual([draft.extracted["period_end"] for draft in drafts], ["2026-12-02", "2025-12-02"])
        self.assertFalse(Statement.objects.exists())
        self.assertFalse(Transaction.objects.exists())
        first_path, second_path = Path(drafts[0].pdf.path), Path(drafts[1].pdf.path)
        self.client.post(reverse("wallet:statement_review", args=[drafts[0].pk]), self.review_data(drafts[0]))
        self.assertFalse(first_path.exists())
        self.assertTrue(second_path.exists())
        self.assertEqual(Statement.objects.count(), 1)
        self.assertEqual(StatementDraft.objects.count(), 1)
        self.assertContains(self.client.get(reverse("wallet:statements")), "2025-12-02")

    def test_batch_failure_is_reported_per_file_without_discarding_valid_previews(self):
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk,
            "pdf": [
                SimpleUploadedFile("valid.pdf", sample_pdf(SAMPLES["chase"])),
                SimpleUploadedFile("broken.pdf", b"bad PDF content"),
                SimpleUploadedFile("wrong-bank.pdf", sample_pdf(SAMPLES["bofa"])),
            ],
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["ready_count"], 1)
        self.assertEqual(response.context["error_count"], 2)
        self.assertContains(response, "does not appear to be a PDF")
        self.assertContains(response, "does not match")
        self.assertEqual(StatementDraft.objects.count(), 1)
        self.assertEqual(len(list(Path(self.temp.name).glob("*.pdf"))), 1)

    def test_same_pdf_repeated_in_batch_reuses_one_preview(self):
        data = sample_pdf(SAMPLES["chase"])
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk, "pdf": [SimpleUploadedFile("one.pdf", data), SimpleUploadedFile("two.pdf", data)],
        })
        self.assertEqual(response.context["ready_count"], 1)
        self.assertEqual(StatementDraft.objects.count(), 1)

    def test_batch_rejects_manual_date_and_other_users_card(self):
        for changes in [{"closing_date": "2026-12-02"}, {"card": self.other_card.pk}]:
            with self.subTest(changes=changes):
                response = self.client.post(reverse("wallet:statement_upload"), {
                    "card": self.card.pk,
                    "pdf": [SimpleUploadedFile("one.pdf", sample_pdf(SAMPLES["chase"])), SimpleUploadedFile("two.pdf", sample_pdf(SAMPLES["chase"]))],
                    **changes,
                })
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
                self.assertFalse(StatementDraft.objects.exists())

    def test_batch_count_and_total_byte_limits(self):
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk,
            "pdf": [SimpleUploadedFile(f"{index}.pdf", sample_pdf(SAMPLES["chase"])) for index in range(13)],
        })
        self.assertContains(response, "at most 12")
        self.assertFalse(StatementDraft.objects.exists())
        with patch("wallet.upload_handlers.MAX_BATCH_BYTES", 1000):
            response = self.client.post(reverse("wallet:statement_upload"), {
                "card": self.card.pk,
                "pdf": [SimpleUploadedFile("one.pdf", sample_pdf(SAMPLES["chase"])), SimpleUploadedFile("two.pdf", sample_pdf(SAMPLES["chase"]))],
            })
        self.assertContains(response, "combined upload must be 50 MB")
        self.assertFalse(StatementDraft.objects.exists())

    def test_upload_page_allows_multiple_files_and_explains_automatic_dates(self):
        response = self.client.get(reverse("wallet:statement_upload"))
        self.assertContains(response, 'multiple')
        self.assertContains(response, "Closing dates are read from each statement automatically")
        self.assertContains(response, "Closing date could not be read?")

    def test_twelve_months_can_be_uploaded_together(self):
        files = []
        for month in range(1, 13):
            start = date(2025, month, 3)
            end = date(2026, 1, 2) if month == 12 else date(2025, month + 1, 2)
            text = f"Chase\nOpening/Closing Date {start:%m/%d/%y} - {end:%m/%d/%y}\nPrevious Balance $0.00\nNew Balance $10.00\nPURCHASES\n{start:%m/%d} SAMPLE PURCHASE 10.00"
            files.append(SimpleUploadedFile(f"month-{month}.pdf", sample_pdf(text)))
        response = self.client.post(reverse("wallet:statement_upload"), {"card": self.card.pk, "pdf": files})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["ready_count"], 12)
        self.assertEqual(response.context["error_count"], 0)
        self.assertEqual(StatementDraft.objects.count(), 12)
        self.assertEqual(len({draft.extracted["period_end"] for draft in StatementDraft.objects.all()}), 12)
        self.assertFalse(Statement.objects.exists())

    def test_cancel_deletes_pdf_and_records(self):
        draft = self.draft()
        path = Path(draft.pdf.path)
        url = reverse("wallet:statement_cancel", args=[draft.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(path.exists())
        self.assertFalse(Statement.objects.exists())
        self.assertFalse(StatementDraft.objects.exists())

    def test_annual_fee_forecast_only_after_save_and_old_upload_does_not_regress(self):
        self.card.annual_fee = Decimal("95.00")
        self.card.save()
        draft = self.draft()
        self.card.refresh_from_db()
        self.assertIsNone(self.card.next_annual_fee_on)
        self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        self.card.refresh_from_db()
        self.assertEqual(self.card.next_annual_fee_on, date(2027, 12, 1))
        self.upload(text=SAMPLES["chase"].replace("/26", "/25"))
        older = StatementDraft.objects.get()
        self.client.post(reverse("wallet:statement_review", args=[older.pk]), self.review_data(older))
        self.card.refresh_from_db()
        self.assertEqual(self.card.next_annual_fee_on, date(2027, 12, 1))
        self.other_card.refresh_from_db()
        self.assertIsNone(self.other_card.next_annual_fee_on)

    def test_fee_forecast_prefers_posted_date(self):
        self.card.issuer = "bofa"
        self.card.annual_fee = Decimal("95.00")
        self.card.save()
        self.upload(text=SAMPLES["bofa"])
        draft = StatementDraft.objects.get()
        self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        self.card.refresh_from_db()
        self.assertEqual(self.card.next_annual_fee_on, date(2027, 12, 2))

    def test_excluded_fee_does_not_create_forecast(self):
        self.card.annual_fee = Decimal("95.00")
        self.card.save()
        draft = self.draft()
        data = self.review_data(draft)
        data["tx-2-DELETE"] = "on"
        data["closing_balance"] = "54.00"
        self.assertEqual(self.client.post(reverse("wallet:statement_review", args=[draft.pk]), data).status_code, 302)
        self.card.refresh_from_db()
        self.assertIsNone(self.card.next_annual_fee_on)

    def test_leap_year_fee_and_nonannual_fees(self):
        from .annual_fees import update_expected_annual_fee
        self.card.annual_fee = Decimal("95.00")
        self.card.save()
        statement = Statement.objects.create(
            card=self.card, fingerprint="x" * 64, period_start=date(2024, 2, 1),
            period_end=date(2024, 2, 29), parser_version="test",
        )
        Transaction.objects.create(
            statement=statement, transaction_date=date(2024, 2, 29),
            description="ANNUAL MEMBERSHIP FEE", original_description="ANNUAL MEMBERSHIP FEE",
            amount=95, kind="fee", source_page=1,
        )
        Transaction.objects.create(
            statement=statement, transaction_date=date(2024, 3, 1),
            description="LATE FEE", original_description="LATE FEE",
            amount=30, kind="fee", source_page=1,
        )
        update_expected_annual_fee(self.card)
        self.card.refresh_from_db()
        self.assertEqual(self.card.next_annual_fee_on, date(2025, 2, 28))

    def test_other_user_cannot_review_save_cancel_or_view_statement(self):
        draft = self.draft()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("wallet:statement_review", args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft)).status_code, 404)
        self.assertEqual(self.client.post(reverse("wallet:statement_cancel", args=[draft.pk])).status_code, 404)
        listing = self.client.get(reverse("wallet:statements"))
        self.assertNotContains(listing, "My Chase")
        self.client.force_login(self.owner)
        self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        statement = Statement.objects.get()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("wallet:statement_detail", args=[statement.pk])).status_code, 404)

    def test_cannot_upload_to_other_users_card(self):
        response = self.upload(card=self.other_card)
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "card", "Select a valid choice. That choice is not one of the available choices.")
        self.assertFalse(StatementDraft.objects.exists())

    def test_repeated_upload_reuses_draft_and_saved_file_is_rejected(self):
        draft = self.draft()
        self.upload()
        self.assertEqual(StatementDraft.objects.count(), 1)
        self.assertEqual(len(list(Path(self.temp.name).glob("*.pdf"))), 1)
        self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        response = self.upload()
        self.assertContains(response, "already been imported")
        self.assertFalse(StatementDraft.objects.exists())

    def test_reupload_refreshes_outdated_parser_preview_without_duplicate(self):
        draft = self.draft()
        path = Path(draft.pdf.path)
        draft.extracted["parser_version"] = "outdated-test-parser"
        draft.extracted["rows"] = []
        draft.save(update_fields=["extracted"])
        response = self.upload()
        draft.refresh_from_db()
        self.assertRedirects(response, reverse("wallet:statement_review", args=[draft.pk]))
        self.assertEqual(len(draft.extracted["rows"]), 3)
        self.assertEqual(StatementDraft.objects.count(), 1)
        self.assertEqual(Path(draft.pdf.path), path)
        self.assertTrue(path.exists())

    def test_different_pdf_same_statement_period_cannot_duplicate(self):
        draft = self.draft()
        self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        self.upload(text=SAMPLES["chase"] + "\nDifferent PDF version")
        second_draft = StatementDraft.objects.get()
        response = self.client.post(reverse("wallet:statement_review", args=[second_draft.pk]), self.review_data(second_draft))
        self.assertContains(response, "statement period overlaps")
        self.assertEqual(Statement.objects.count(), 1)
        self.assertTrue(Path(second_draft.pdf.path).exists())

    def test_review_required_but_balance_mismatch_does_not_block_saving(self):
        draft = self.draft()
        data = self.review_data(draft)
        url = reverse("wallet:statement_review", args=[draft.pk])
        del data["reviewed"]
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertFalse(Statement.objects.exists())
        data["reviewed"] = "on"
        data["tx-1-amount"] = "55.00"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(Statement.objects.count(), 1)

    def test_missing_balances_do_not_block_saving_or_show_balance_check(self):
        draft = self.draft()
        url = reverse("wallet:statement_review", args=[draft.pk])
        response = self.client.get(url)
        self.assertNotContains(response, "Balance check")
        self.assertNotContains(response, "accept_unreconciled")
        data = self.review_data(draft)
        data["opening_balance"] = ""
        data["closing_balance"] = ""
        self.assertRedirects(self.client.post(url, data), reverse("wallet:statements"))
        self.assertEqual(Statement.objects.count(), 1)

    def test_exclude_and_add_rows_preserving_same_day_legitimate_duplicates(self):
        draft = self.draft()
        data = self.review_data(draft)
        data["tx-1-DELETE"] = "on"
        data["tx-TOTAL_FORMS"] = 5
        for index in [3, 4]:
            for key, value in {"transaction_date": "2026-11-15", "posted_date": "", "description": "Same shop", "kind": "purchase", "amount": "27.00"}.items():
                data[f"tx-{index}-{key}"] = value
        self.assertEqual(self.client.post(reverse("wallet:statement_review", args=[draft.pk]), data).status_code, 302)
        statement = Statement.objects.get()
        self.assertEqual(statement.transactions.count(), 4)
        self.assertEqual(statement.transactions.filter(description="Same shop").count(), 2)

    def test_bad_dates_signs_and_management_counts_do_not_save(self):
        draft = self.draft()
        for changes in [{"period_start": "2027-01-01"}, {"tx-0-amount": "100.00"}, {"tx-TOTAL_FORMS": "1", "tx-INITIAL_FORMS": "1"}, {"tx-TOTAL_FORMS": "100000"}]:
            with self.subTest(changes=changes):
                data = {**self.review_data(draft), **changes}
                self.assertEqual(self.client.post(reverse("wallet:statement_review", args=[draft.pk]), data).status_code, 200)
                self.assertFalse(Statement.objects.exists())
                self.assertTrue(Path(draft.pdf.path).exists())

    def test_atomic_rollback_keeps_pdf_for_retry(self):
        draft = self.draft()
        with patch("wallet.imports.Transaction.objects.bulk_create", side_effect=IntegrityError):
            response = self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Statement.objects.exists())
        self.assertTrue(Path(draft.pdf.path).exists())

    def test_cleanup_expired_preview_and_saved_pdf_deletion_retry(self):
        draft = self.draft()
        path = Path(draft.pdf.path)
        with patch("wallet.statement_views.discard_draft", side_effect=OSError):
            self.client.post(reverse("wallet:statement_review", args=[draft.pk]), self.review_data(draft))
        self.assertTrue(path.exists())
        self.assertEqual(Statement.objects.count(), 1)
        call_command("cleanup_statement_uploads", stdout=StringIO())
        self.assertFalse(path.exists())
        self.assertFalse(StatementDraft.objects.exists())
        self.upload(text=SAMPLES["chase"] + "\nNew PDF version")
        draft = StatementDraft.objects.get()
        path = Path(draft.pdf.path)
        draft.expires_at = timezone.now() - timedelta(seconds=1)
        draft.save()
        self.assertEqual(self.client.get(reverse("wallet:statement_review", args=[draft.pk])).status_code, 404)
        self.assertFalse(path.exists())

    def test_bad_file_and_bank_do_not_leave_pdf(self):
        response = self.upload(text=SAMPLES["bofa"])
        self.assertContains(response, "does not match")
        response = self.client.post(reverse("wallet:statement_upload"), {"card": self.card.pk, "pdf": SimpleUploadedFile("fake.pdf", b"not pdf")})
        self.assertContains(response, "does not appear to be a PDF")
        self.assertFalse(list(Path(self.temp.name).glob("*.pdf")))

    def test_oversized_upload_is_rejected_before_processing(self):
        response = self.client.post(reverse("wallet:statement_upload"), {
            "card": self.card.pk, "pdf": SimpleUploadedFile("large.pdf", b"%PDF-" + b"x" * (10 * 1024 * 1024)),
        })
        self.assertContains(response, "10 MB or smaller")
        self.assertFalse(StatementDraft.objects.exists())

    def test_cascading_account_delete_removes_draft_pdf(self):
        draft = self.draft()
        path = Path(draft.pdf.path)
        with self.captureOnCommitCallbacks(execute=True):
            self.owner.delete()
        self.assertFalse(path.exists())
        self.assertFalse(StatementDraft.objects.exists())

    def test_routes_require_login_and_mutations_require_csrf(self):
        draft = self.draft()
        client = Client(enforce_csrf_checks=True)
        for name, args in [("statements", []), ("statement_upload", []), ("statement_review", [draft.pk]), ("statement_detail", [99])]:
            self.assertEqual(client.get(reverse(f"wallet:{name}", args=args)).status_code, 302)
        client.force_login(self.owner)
        for name, args in [("statement_upload", []), ("statement_review", [draft.pk]), ("statement_cancel", [draft.pk])]:
            self.assertEqual(client.post(reverse(f"wallet:{name}", args=args)).status_code, 403)
        self.assertEqual(self.client.get(f"/media/{draft.pdf.name}").status_code, 404)
        with self.assertRaises(ValueError):
            draft.pdf.url

    def test_confirm_all_saves_owned_drafts_deletes_pdfs_and_preserves_other_users(self):
        first = self.draft()
        self.upload(text=SAMPLES["chase"].replace("/26", "/25"))
        other = make_draft(self.other_card, sample_pdf(SAMPLES["chase"]))
        own_paths = [Path(draft.pdf.path) for draft in StatementDraft.objects.filter(card=self.card)]
        other_path = Path(other.pdf.path)
        url = reverse("wallet:statement_confirm_all")
        page = self.client.get(url)
        self.assertEqual(len(page.context["drafts"]), 2)
        self.assertNotContains(page, "Private Other Card")
        response = self.client.post(url, {"selection": page.context["selection"], "confirm": "yes"})
        self.assertRedirects(response, reverse("wallet:statements"))
        self.assertEqual(Statement.objects.filter(card=self.card).count(), 2)
        self.assertEqual(Transaction.objects.count(), 6)
        self.assertTrue(all(not path.exists() for path in own_paths))
        self.assertTrue(other_path.exists())
        self.assertTrue(StatementDraft.objects.filter(pk=other.pk).exists())

    def test_confirm_all_does_not_include_uploads_added_after_confirmation_page(self):
        self.draft()
        url = reverse("wallet:statement_confirm_all")
        page = self.client.get(url)
        self.upload(text=SAMPLES["chase"].replace("/26", "/25"))
        self.client.post(url, {"selection": page.context["selection"], "confirm": "yes"})
        self.assertEqual(Statement.objects.count(), 1)
        self.assertEqual(StatementDraft.objects.count(), 1)

    def test_confirm_all_keeps_overlapping_or_invalid_previews_for_individual_review(self):
        self.draft()
        self.upload(text=SAMPLES["chase"] + "\nAnother export of this period")
        self.upload(text=SAMPLES["chase"].replace("/26", "/25"))
        invalid = StatementDraft.objects.get(extracted__period_end="2025-12-02")
        invalid.extracted["rows"][0]["transaction_date"] = "not-a-date"
        invalid.save()
        url = reverse("wallet:statement_confirm_all")
        page = self.client.get(url)
        response = self.client.post(url, {"selection": page.context["selection"], "confirm": "yes"}, follow=True)
        self.assertContains(response, "2 statement(s) need attention")
        self.assertEqual(Statement.objects.count(), 1)
        self.assertEqual(StatementDraft.objects.count(), 2)
        self.assertTrue(all(Path(draft.pdf.path).exists() for draft in StatementDraft.objects.all()))

    def test_confirm_all_requires_confirmation_and_untampered_owner_bound_selection(self):
        draft = self.draft()
        url = reverse("wallet:statement_confirm_all")
        selection = self.client.get(url).context["selection"]
        self.client.post(url, {"selection": selection})
        self.client.post(url, {"selection": selection + "tampered", "confirm": "yes"})
        self.client.force_login(self.other)
        self.client.post(url, {"selection": selection, "confirm": "yes"})
        self.assertFalse(Statement.objects.exists())
        self.assertTrue(Path(draft.pdf.path).exists())

    def test_confirm_all_requires_login_and_csrf_and_rejects_expired_preview(self):
        draft = self.draft()
        url = reverse("wallet:statement_confirm_all")
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get(url).status_code, 302)
        client.force_login(self.owner)
        self.assertEqual(client.post(url, {}).status_code, 403)
        selection = self.client.get(url).context["selection"]
        draft.expires_at = timezone.now() - timedelta(seconds=1)
        draft.save()
        self.client.post(url, {"selection": selection, "confirm": "yes"})
        self.assertFalse(Statement.objects.exists())

    def test_confirm_all_pdf_deletion_failure_retains_cleanup_tracking(self):
        draft = self.draft()
        url = reverse("wallet:statement_confirm_all")
        selection = self.client.get(url).context["selection"]
        with patch("wallet.statement_views.discard_draft", side_effect=OSError):
            response = self.client.post(url, {"selection": selection, "confirm": "yes"}, follow=True)
        self.assertContains(response, "deletion is pending")
        self.assertEqual(Statement.objects.count(), 1)
        draft.refresh_from_db()
        self.assertIsNotNone(draft.saved_statement_id)
        self.assertTrue(Path(draft.pdf.path).exists())


class PreviewTests(TestCase):
    def test_public_preview_is_static_and_read_only(self):
        owner = get_user_model().objects.create_user("private")
        Card.objects.create(owner=owner, issuer="chase", name="SECRET CARD NAME")
        response = self.client.get(reverse("wallet:preview"))
        self.assertContains(response, "fictional sample data")
        self.assertNotContains(response, "SECRET CARD NAME")
        self.assertEqual(self.client.post(reverse("wallet:preview")).status_code, 405)

    def test_login_actions(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, ">Sign In</button>")
        self.assertContains(response, 'href="/preview/">Preview App</a>')
