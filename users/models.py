from django.contrib.auth.models import AbstractUser
from django.db import models
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

class User(AbstractUser):
    email = models.EmailField("email address", unique=True)

    def __str__(self):
        return self.username

class Profile(models.Model):
    class Currency(models.TextChoices):
        TND = "TND", "TND"
        EUR = "EUR", "EUR"
        USD = "USD", "USD"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    currency = models.CharField(
        max_length=3, choices=Currency.choices, default=Currency.TND
    )
    monthly_income = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )

    def __str__(self):
        return f"Profile of {self.user}"