from decimal import Decimal
import uuid

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models

from .storage import statement_storage
from .spending import CATEGORY_CHOICES
from .choice_categories import CUSTOMIZED_CASH_CHOICES, is_customized_cash


class Card(models.Model):
    class Network(models.TextChoices):
        VISA = "visa", "Visa"
        MASTERCARD = "mastercard", "Mastercard"
        DISCOVER = "discover", "Discover"
        AMEX = "amex", "American Express"

    class Issuer(models.TextChoices):
        BOFA = "bofa", "Bank of America"
        CHASE = "chase", "Chase"
        CAPITAL_ONE = "capital_one", "Capital One"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cards")
    name = models.CharField(max_length=100)
    issuer = models.CharField(max_length=20, choices=Issuer.choices)
    network = models.CharField(max_length=12, choices=Network.choices, blank=True)
    choice_category = models.CharField("Customized Cash rewards category", max_length=25, choices=CUSTOMIZED_CASH_CHOICES, blank=True)
    last_four = models.CharField(
        "last four digits", max_length=4, blank=True,
        validators=[RegexValidator(r"\A[0-9]{4}\Z", "Enter exactly four digits.")],
    )
    annual_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    credit_limit = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    opened_on = models.DateField("opening date", null=True, blank=True)
    next_annual_fee_on = models.DateField("next expected annual fee", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["issuer", "name", "pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(annual_fee__gte=0), name="card_annual_fee_nonnegative"),
            models.CheckConstraint(
                condition=models.Q(credit_limit__isnull=True) | models.Q(credit_limit__gte=0),
                name="card_credit_limit_nonnegative",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_customized_cash(self):
        return is_customized_cash(self)

    @property
    def bank_logo(self):
        extension = "ico" if self.issuer == self.Issuer.CAPITAL_ONE else "svg"
        return f"brands/{self.issuer}.{extension}"

    @property
    def network_logo(self):
        return f"brands/{self.network}.svg" if self.network else ""


class BenefitCreditState(models.Model):
    card = models.ForeignKey(Card, on_delete=models.CASCADE, related_name="credit_states")
    credit_key = models.CharField(max_length=50)
    allowance = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])
    used_amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])
    period_start = models.DateField()
    period_end = models.DateField()
    expires_on = models.DateField(null=True, blank=True)
    used_on = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["card", "credit_key"], name="unique_card_credit_state"),
            models.CheckConstraint(condition=models.Q(allowance__gte=0) & models.Q(used_amount__gte=0) & models.Q(used_amount__lte=models.F("allowance")), name="credit_usage_within_allowance"),
            models.CheckConstraint(condition=models.Q(period_end__gte=models.F("period_start")), name="credit_period_in_order"),
        ]

    @property
    def remaining(self):
        return self.allowance - self.used_amount


class StatementDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    card = models.ForeignKey(Card, on_delete=models.CASCADE, related_name="statement_drafts")
    fingerprint = models.CharField(max_length=64)
    pdf = models.FileField(storage=statement_storage, max_length=100)
    extracted = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    saved_statement = models.ForeignKey("Statement", null=True, blank=True, on_delete=models.SET_NULL)


class Statement(models.Model):
    card = models.ForeignKey(Card, on_delete=models.CASCADE, related_name="statements")
    fingerprint = models.CharField(max_length=64)
    period_start = models.DateField()
    period_end = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    closing_balance = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    parser_version = models.CharField(max_length=30)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_end", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["card", "fingerprint"], name="statement_unique_file_per_card"),
            models.UniqueConstraint(fields=["card", "period_start", "period_end"], name="statement_unique_period_per_card"),
            models.CheckConstraint(condition=models.Q(period_end__gte=models.F("period_start")), name="statement_period_order"),
        ]


class Transaction(models.Model):
    class Kind(models.TextChoices):
        PURCHASE = "purchase", "Purchase"
        PAYMENT = "payment", "Payment"
        CREDIT = "credit", "Refund / credit"
        FEE = "fee", "Fee"
        INTEREST = "interest", "Interest"

    statement = models.ForeignKey(Statement, on_delete=models.CASCADE, related_name="transactions")
    transaction_date = models.DateField()
    posted_date = models.DateField(null=True, blank=True)
    description = models.CharField(max_length=300)
    original_description = models.CharField(max_length=300)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    source_page = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["transaction_date", "pk"]


class MerchantCategoryRule(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="merchant_category_rules")
    merchant_key = models.CharField(max_length=64)
    merchant_name = models.CharField(max_length=300)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "merchant_key"], name="merchant_category_unique_per_owner"),
        ]
