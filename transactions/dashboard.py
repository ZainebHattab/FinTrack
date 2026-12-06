"""Dashboard aggregations: pure functions, no HTTP. Everything is for ONE currency."""
import re
from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from accounts.models import Account
from users.models import Profile

from .models import Category, Transaction

CENT = Decimal("0.01")
TREND_MONTHS = 6
MIN_YEAR, MAX_YEAR = 1900, 2100
_MONTH_RE = re.compile(r"(\d{4})-(\d{2})", re.ASCII)


# ---------- small helpers ----------


def money(value):
    """Decimal with exactly 2 decimals (None -> 0.00)."""
    return (value or Decimal("0")).quantize(CENT)


def number(value):
    """Decimal -> float, ONLY for chart data."""
    return float(money(value))


def parse_month(value):
    """'YYYY-MM' -> date(1st of the month), or None if invalid."""
    match = _MONTH_RE.fullmatch(value or "")
    if not match:
        return None
    year, month = int(match[1]), int(match[2])
    if not (MIN_YEAR <= year <= MAX_YEAR and 1 <= month <= 12):
        return None
    return date(year, month, 1)


def shift_month(first, delta):
    index = first.year * 12 + (first.month - 1) + delta
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def month_label(first):
    return f"{first.year:04d}-{first.month:02d}"


def resolve_currency(value, default):
    return value if value in Profile.Currency.values else default


def user_currencies(user, fallback):
    codes = list(
        Account.objects.filter(user=user)
        .order_by("currency")
        .values_list("currency", flat=True)
        .distinct()
    )
    return codes or [fallback]


# ---------- queries ----------


def _transactions(user, currency, start, end):
    """The user's transactions in one currency, start <= date < end."""
    return Transaction.objects.filter(
        account__user=user,
        account__currency=currency,
        date__gte=start,
        date__lt=end,
    )


def _sum_of(category_type):
    return Sum("amount", filter=Q(category__type=category_type))


def summary(user, currency, month):
    totals = _transactions(user, currency, month, shift_month(month, 1)).aggregate(
        income=_sum_of(Category.Type.INCOME),
        expense=_sum_of(Category.Type.EXPENSE),
    )
    income, expense = money(totals["income"]), money(totals["expense"])
    return {"income": income, "expense": expense, "net": income - expense}


def spending_by_category(user, currency, month):
    rows = (
        _transactions(user, currency, month, shift_month(month, 1))
        .filter(category__type=Category.Type.EXPENSE)
        .values("category_id", "category__name")
        .annotate(total=Sum("amount"))
        .order_by("-total", "category__name")
    )
    return {
        "labels": [r["category__name"] for r in rows],
        "values": [number(r["total"]) for r in rows],
    }


def monthly_trend(user, currency, month):
    months = [shift_month(month, i) for i in range(-(TREND_MONTHS - 1), 1)]
    rows = (
        _transactions(user, currency, months[0], shift_month(month, 1))
        .annotate(m=TruncMonth("date"))
        .values("m")
        .annotate(
            income=_sum_of(Category.Type.INCOME),
            expense=_sum_of(Category.Type.EXPENSE),
        )
        .order_by()
    )
    by_month = {r["m"]: r for r in rows}
    if not by_month:  # no data at all in the window -> empty chart
        return {"labels": [], "income": [], "expense": []}
    zero = {"income": None, "expense": None}
    return {
        "labels": [month_label(m) for m in months],
        "income": [number(by_month.get(m, zero)["income"]) for m in months],
        "expense": [number(by_month.get(m, zero)["expense"]) for m in months],
    }


def balance_per_account(user, currency):
    accounts = Account.objects.filter(user=user, currency=currency).order_by("name")
    # Account.balance is the single source of truth (never recomputed here).
    return {
        "labels": [a.name for a in accounts],
        "values": [number(a.balance) for a in accounts],
    }


# ---------- everything the view needs ----------


def build_context(user, currency_param=None, month_param=None, today=None):
    today = today or timezone.localdate()
    profile_currency = user.profile.currency
    currency = resolve_currency(currency_param, profile_currency)
    month = parse_month(month_param) or today.replace(day=1)
    return {
        "currency": currency,
        "currencies": user_currencies(user, profile_currency),
        "month": month,
        "prev_month": month_label(shift_month(month, -1)),
        "next_month": month_label(shift_month(month, 1)),
        "summary": summary(user, currency, month),
        "spending_by_category": spending_by_category(user, currency, month),
        "monthly_trend": monthly_trend(user, currency, month),
        "balance_per_account": balance_per_account(user, currency),
    }