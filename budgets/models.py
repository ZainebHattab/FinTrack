from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum

from transactions.models import Category, Transaction
from users.models import Profile
from django.utils import timezone

class Budget(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="budgets",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name="budgets",
    )
    # Always the 1st of the month (normalized in save()).
    month = models.DateField()
    currency = models.CharField(
        max_length=3,
        choices=Profile.Currency.choices,
        default=Profile.Currency.TND,
    )
    limit_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category__name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "category", "month", "currency"],
                name="unique_budget_user_category_month_currency",
            )
        ]

    def __str__(self):
        return f"{self.category.name} {self.month:%Y-%m} ({self.currency})"

    def save(self, *args, **kwargs):
        self.month = self.month.replace(day=1)
        super().save(*args, **kwargs)

    @property
    def spent(self):
        """Computed from transactions, never stored.

        Only this user's accounts in the budget's currency, this category,
        this month. Amounts of different currencies are never added.
        """
        total = Transaction.objects.filter(
            account__user_id=self.user_id,
            account__currency=self.currency,
            category_id=self.category_id,
            date__year=self.month.year,
            date__month=self.month.month,
        ).aggregate(total=Sum("amount"))["total"]
        return (total or Decimal("0.00")).quantize(Decimal("0.01"))

    @property
    def remaining(self):
        return (self.limit_amount - self.spent).quantize(Decimal("0.01"))

    @property
    def percent(self):
        """Integer, rounded down, can be above 100."""
        return int(self.spent * 100 // self.limit_amount)

    @property
    def bar_percent(self):
        return min(self.percent, 100)

    def reached_thresholds(self):
        """Exact comparison (no rounding): thresholds reached right now."""
        spent = self.spent
        return [
            t
            for t in Alert.Threshold.values
            if spent * 100 >= self.limit_amount * t
        ]

    @property
    def status(self):
        reached = self.reached_thresholds()
        if Alert.Threshold.EXCEEDED in reached:
            return "exceeded"
        if Alert.Threshold.WARNING in reached:
            return "warning"
        return "ok"


class Alert(models.Model):
    class Threshold(models.IntegerChoices):
        WARNING = 80, "80%"
        EXCEEDED = 100, "100%"

    # No user field: ownership is budget__user (same idea as Transaction).
    budget = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        related_name="alerts",
    )
    threshold = models.PositiveSmallIntegerField(choices=Threshold.choices)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["budget", "threshold"],
                name="unique_alert_budget_threshold",
            )
        ]

    def __str__(self):
        return f"{self.threshold}% - {self.budget}"

    @property
    def message(self):
        b = self.budget
        return (
            f"{b.category.name}: {self.threshold}% of your "
            f"{b.limit_amount} {b.currency} budget for {b.month:%B %Y} reached."
        )

class SavingsGoal(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="goals",
    )
    name = models.CharField(max_length=100)
    currency = models.CharField(
        max_length=3,
        choices=Profile.Currency.choices,
        default=Profile.Currency.TND,
    )
    target_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    deadline = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return f"{self.name} ({self.currency})"

    @property
    def saved(self):
        """Sum of the contributions, computed, never stored."""
        total = self.contributions.aggregate(total=Sum("amount"))["total"]
        return (total or Decimal("0.00")).quantize(Decimal("0.01"))

    @property
    def remaining(self):
        """Never negative."""
        return max(self.target_amount - self.saved, Decimal("0.00")).quantize(
            Decimal("0.01")
        )

    @property
    def percent(self):
        """Integer, rounded down, can be above 100."""
        return int(self.saved * 100 // self.target_amount)

    @property
    def bar_percent(self):
        return min(self.percent, 100)

    @property
    def status(self):
        if self.saved >= self.target_amount:
            return "achieved"
        if self.deadline and self.deadline < timezone.localdate():
            return "overdue"
        return "in_progress"


class GoalContribution(models.Model):
    # No user field: ownership is goal__user (same idea as Alert and Transaction).
    # Amounts have no currency of their own: it is the goal's currency.
    goal = models.ForeignKey(
        SavingsGoal,
        on_delete=models.CASCADE,
        related_name="contributions",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    date = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.date} {self.amount} -> {self.goal}"