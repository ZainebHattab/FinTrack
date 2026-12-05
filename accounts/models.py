from decimal import Decimal

from django.conf import settings
from django.db import models

from users.models import Profile
from django.db.models import Case, DecimalField, F, Sum, When

class Account(models.Model):
    class Type(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank account"
        SAVINGS = "savings", "Savings"
        CARD = "card", "Card"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="accounts",
    )
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=10, choices=Type.choices)
    currency = models.CharField(
        max_length=3,
        choices=Profile.Currency.choices,
        default=Profile.Currency.TND,
    )
    initial_balance = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.currency})"

    def transactions_total(self):
        """Net sum of this account's transactions.

        Days 6-7: replace the body with an aggregate over the Transaction
        model. This is the only place that needs to change.
        """
        return Decimal("0.00")

    @property
    def balance(self):
        """Always computed, never stored. Per-account, in the account's own currency."""
        return (self.initial_balance + self.transactions_total()).quantize(
            Decimal("0.01")
        )
    def transactions_total(self):
        """Net sum of this account's transactions: income adds, expense subtracts."""
        from transactions.models import Category

        total = self.transactions.aggregate(
            total=Sum(
                Case(
                    When(category__type=Category.Type.INCOME, then=F("amount")),
                    When(category__type=Category.Type.EXPENSE, then=-F("amount")),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                )
            )
        )["total"]
        return total or Decimal("0.00")