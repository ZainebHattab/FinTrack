import json
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from . import dashboard
from .models import Category, Transaction

User = get_user_model()

D = date
DEC = D(2026, 12, 1)

PLACEHOLDER_TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [
                (
                    "django.template.loaders.locmem.Loader",
                    {
                        "transactions/dashboard.html": (
                            "{{ currency }}|{{ month|date:'Y-m' }}"
                            "{{ spending_by_category|json_script:'spending' }}"
                            "{{ monthly_trend|json_script:'trend' }}"
                            "{{ balance_per_account|json_script:'balances' }}"
                        ),
                    },
                )
            ],
        },
    }
]


def make_user(username):
    return User.objects.create_user(
        username, email=f"{username}@example.com", password="pass12345"
    )


def make_account(user, name="Bank", currency="TND", initial="0.00"):
    return Account.objects.create(
        user=user,
        name=name,
        type=Account.Type.BANK,
        currency=currency,
        initial_balance=Decimal(initial),
    )


def make_category(user, name, type):
    return Category.objects.get_or_create(user=user, name=name, type=type)[0]


def add(account, category, amount, on):
    return Transaction.objects.create(
        account=account, category=category, amount=Decimal(amount), date=on
    )


class DashboardData(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user("alice")
        cls.bob = make_user("bob")
        cls.bank = make_account(cls.alice, "Bank", "TND", "100.00")
        cls.euro = make_account(cls.alice, "Euro", "EUR", "50.00")
        cls.salary = make_category(cls.alice, "Dash salary", Category.Type.INCOME)
        cls.food = make_category(cls.alice, "Dash food", Category.Type.EXPENSE)
        cls.rent = make_category(cls.alice, "Dash rent", Category.Type.EXPENSE)
        cls.bobs = make_account(cls.bob, "Bobs", "TND", "5000.00")
        cls.bob_salary = make_category(cls.bob, "Dash salary", Category.Type.INCOME)
        cls.bob_food = make_category(cls.bob, "Dash food", Category.Type.EXPENSE)


class HelperTests(DashboardData):
    def test_parse_month_valid(self):
        self.assertEqual(dashboard.parse_month("2026-12"), D(2026, 12, 1))
        self.assertEqual(dashboard.parse_month("2027-01"), D(2027, 1, 1))

    def test_parse_month_invalid(self):
        for value in (
            None, "", "2026-13", "2026-00", "2026-1", "26-12", "abcd-ef",
            "1899-12", "2101-01", "2026-12-01", " 2026-12", "2026/12", "٢٠٢٦-١٢",
        ):
            with self.subTest(value=value):
                self.assertIsNone(dashboard.parse_month(value))

    def test_shift_month_across_years(self):
        self.assertEqual(dashboard.shift_month(DEC, 1), D(2027, 1, 1))
        self.assertEqual(dashboard.shift_month(D(2026, 1, 1), -1), D(2025, 12, 1))
        self.assertEqual(dashboard.shift_month(DEC, -11), D(2026, 1, 1))
        self.assertEqual(dashboard.shift_month(DEC, 0), DEC)

    def test_resolve_currency(self):
        self.assertEqual(dashboard.resolve_currency("EUR", "TND"), "EUR")
        for bad in (None, "", "eur", "GBP"):
            self.assertEqual(dashboard.resolve_currency(bad, "TND"), "TND")


class SummaryTests(DashboardData):
    def test_month_boundaries(self):
        add(self.bank, self.salary, "1000", D(2026, 11, 30))  # previous month
        add(self.bank, self.salary, "500", D(2026, 12, 1))  # first day: in
        add(self.bank, self.food, "30.50", D(2026, 12, 31))  # last day: in
        add(self.bank, self.food, "99", D(2027, 1, 1))  # next month
        s = dashboard.summary(self.alice, "TND", DEC)
        self.assertEqual(s["income"], Decimal("500.00"))
        self.assertEqual(s["expense"], Decimal("30.50"))
        self.assertEqual(s["net"], Decimal("469.50"))
        nov = dashboard.summary(self.alice, "TND", D(2026, 11, 1))
        self.assertEqual(nov["income"], Decimal("1000.00"))
        self.assertEqual(nov["expense"], Decimal("0.00"))

    def test_empty_month_is_zero_with_two_decimals(self):
        s = dashboard.summary(self.alice, "TND", DEC)
        self.assertEqual(
            {k: str(v) for k, v in s.items()},
            {"income": "0.00", "expense": "0.00", "net": "0.00"},
        )

    def test_net_can_be_negative(self):
        add(self.bank, self.food, "40", D(2026, 12, 3))
        self.assertEqual(
            dashboard.summary(self.alice, "TND", DEC)["net"], Decimal("-40.00")
        )

    def test_currencies_never_mixed(self):
        add(self.bank, self.salary, "100", D(2026, 12, 5))
        add(self.euro, self.salary, "7", D(2026, 12, 5))
        self.assertEqual(
            dashboard.summary(self.alice, "TND", DEC)["income"], Decimal("100.00")
        )
        self.assertEqual(
            dashboard.summary(self.alice, "EUR", DEC)["income"], Decimal("7.00")
        )
        self.assertEqual(
            dashboard.summary(self.alice, "USD", DEC)["income"], Decimal("0.00")
        )

    def test_other_users_data_ignored(self):
        add(self.bobs, self.bob_salary, "9999", D(2026, 12, 5))
        add(self.bobs, self.bob_food, "1", D(2026, 12, 5))
        s = dashboard.summary(self.alice, "TND", DEC)
        self.assertEqual(s["income"], Decimal("0.00"))
        self.assertEqual(s["expense"], Decimal("0.00"))


class SpendingByCategoryTests(DashboardData):
    def test_aggregated_sorted_and_filtered(self):
        add(self.bank, self.food, "10", D(2026, 12, 2))
        add(self.bank, self.food, "15", D(2026, 12, 5))  # food = 25
        add(self.bank, self.rent, "300", D(2026, 12, 1))
        add(self.bank, self.salary, "2000", D(2026, 12, 1))  # income: ignored
        add(self.bank, self.food, "77", D(2026, 11, 30))  # other month
        add(self.euro, self.food, "88", D(2026, 12, 2))  # other currency
        add(self.bobs, self.bob_food, "99", D(2026, 12, 2))  # other user
        result = dashboard.spending_by_category(self.alice, "TND", DEC)
        self.assertEqual(result["labels"], ["Dash rent", "Dash food"])
        self.assertEqual(result["values"], [300.0, 25.0])

    def test_decimal_sum_is_exact_before_float_conversion(self):
        for day in (1, 2, 3):
            add(self.bank, self.food, "0.10", D(2026, 12, day))
        result = dashboard.spending_by_category(self.alice, "TND", DEC)
        self.assertEqual(result["values"], [0.3])  # float sum would give 0.30000000000000004

    def test_empty(self):
        add(self.bank, self.salary, "10", D(2026, 12, 1))  # income only
        self.assertEqual(
            dashboard.spending_by_category(self.alice, "TND", DEC),
            {"labels": [], "values": []},
        )


class MonthlyTrendTests(DashboardData):
    def test_window_order_zero_fill_and_edges(self):
        add(self.bank, self.salary, "999", D(2026, 6, 30))  # just before window
        add(self.bank, self.salary, "100", D(2026, 7, 1))  # first day of window
        add(self.bank, self.food, "40", D(2026, 9, 15))
        add(self.bank, self.salary, "10", D(2026, 12, 31))
        add(self.bank, self.food, "5", D(2026, 12, 31))
        add(self.bank, self.food, "999", D(2027, 1, 1))  # just after window
        trend = dashboard.monthly_trend(self.alice, "TND", DEC)
        self.assertEqual(
            trend["labels"],
            ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"],
        )
        self.assertEqual(trend["income"], [100.0, 0, 0, 0, 0, 10.0])
        self.assertEqual(trend["expense"], [0, 0, 40.0, 0, 0, 5.0])

    def test_window_crosses_year_boundary(self):
        add(self.bank, self.food, "12", D(2027, 1, 10))
        trend = dashboard.monthly_trend(self.alice, "TND", D(2027, 2, 1))
        self.assertEqual(len(trend["labels"]), 6)
        self.assertEqual(trend["labels"][0], "2026-09")
        self.assertEqual(trend["labels"][-1], "2027-02")
        self.assertEqual(trend["expense"][4], 12.0)  # 2027-01

    def test_no_data_in_window_means_empty_lists(self):
        add(self.bank, self.food, "5", D(2026, 1, 1))  # far outside the window
        add(self.euro, self.food, "5", D(2026, 12, 1))  # other currency
        add(self.bobs, self.bob_food, "5", D(2026, 12, 1))  # other user
        self.assertEqual(
            dashboard.monthly_trend(self.alice, "TND", DEC),
            {"labels": [], "income": [], "expense": []},
        )

    def test_currencies_separated(self):
        add(self.bank, self.salary, "100", D(2026, 12, 5))
        add(self.euro, self.salary, "7", D(2026, 12, 5))
        self.assertEqual(
            dashboard.monthly_trend(self.alice, "TND", DEC)["income"][-1], 100.0
        )
        self.assertEqual(
            dashboard.monthly_trend(self.alice, "EUR", DEC)["income"][-1], 7.0
        )


class BalancePerAccountTests(DashboardData):
    def test_ordered_by_name_selected_currency_only(self):
        make_account(self.alice, "Alpha", "TND", "-20.00")
        add(self.bank, self.salary, "1000", D(2026, 12, 1))
        add(self.bank, self.food, "200", D(2026, 12, 2))
        result = dashboard.balance_per_account(self.alice, "TND")
        self.assertEqual(result["labels"], ["Alpha", "Bank"])  # no Euro, no Bobs
        self.assertEqual(result["values"], [-20.0, 900.0])

    def test_matches_account_balance(self):
        add(self.bank, self.salary, "33.33", D(2026, 12, 1))
        result = dashboard.balance_per_account(self.alice, "TND")
        self.assertEqual(result["values"], [float(self.bank.balance)])

    def test_balance_ignores_selected_month(self):
        add(self.bank, self.salary, "10", D(2020, 1, 1))
        self.assertEqual(
            dashboard.balance_per_account(self.alice, "TND")["values"], [110.0]
        )

    def test_no_account_in_currency(self):
        self.assertEqual(
            dashboard.balance_per_account(self.alice, "USD"),
            {"labels": [], "values": []},
        )


class BuildContextTests(DashboardData):
    today = D(2026, 12, 15)

    def test_defaults(self):
        ctx = dashboard.build_context(self.alice, today=self.today)
        self.assertEqual(ctx["currency"], "TND")
        self.assertEqual(ctx["currencies"], ["EUR", "TND"])
        self.assertEqual(ctx["month"], DEC)
        self.assertEqual(ctx["prev_month"], "2026-11")
        self.assertEqual(ctx["next_month"], "2027-01")

    def test_prev_next_around_january(self):
        ctx = dashboard.build_context(self.alice, month_param="2026-01")
        self.assertEqual(ctx["prev_month"], "2025-12")
        self.assertEqual(ctx["next_month"], "2026-02")

    def test_invalid_params_fall_back_silently(self):
        for currency, month in (("XXX", "2026-13"), ("eur", "nope"), ("", "")):
            with self.subTest(currency=currency, month=month):
                ctx = dashboard.build_context(
                    self.alice, currency, month, today=self.today
                )
                self.assertEqual(ctx["currency"], "TND")
                self.assertEqual(ctx["month"], DEC)

    def test_default_currency_is_profile_currency(self):
        self.alice.profile.currency = "EUR"
        self.alice.profile.save()
        ctx = dashboard.build_context(self.alice, today=self.today)
        self.assertEqual(ctx["currency"], "EUR")

    def test_user_without_accounts(self):
        carol = make_user("carol")
        ctx = dashboard.build_context(carol, today=self.today)
        self.assertEqual(ctx["currencies"], ["TND"])
        self.assertEqual(ctx["summary"]["net"], Decimal("0.00"))
        for key in ("spending_by_category", "balance_per_account"):
            self.assertEqual(ctx[key]["labels"], [])
        self.assertEqual(ctx["monthly_trend"]["labels"], [])

    def test_user_with_data_in_several_currencies(self):
        usd = make_account(self.alice, "Dollar", "USD")
        add(self.bank, self.salary, "10", D(2026, 12, 5))
        add(self.euro, self.salary, "7", D(2026, 12, 5))
        add(usd, self.salary, "1", D(2026, 12, 5))
        self.assertEqual(
            dashboard.build_context(self.alice, today=self.today)["currencies"],
            ["EUR", "TND", "USD"],
        )
        for code, expected in (("TND", "10.00"), ("EUR", "7.00"), ("USD", "1.00")):
            with self.subTest(currency=code):
                ctx = dashboard.build_context(
                    self.alice, code, "2026-12", today=self.today
                )
                self.assertEqual(ctx["summary"]["income"], Decimal(expected))
                self.assertEqual(ctx["monthly_trend"]["income"][-1], float(expected))

    def test_chart_data_is_plain_json_numbers(self):
        add(self.bank, self.salary, "10.10", D(2026, 12, 5))
        add(self.bank, self.food, "3.30", D(2026, 12, 6))
        ctx = dashboard.build_context(self.alice, today=self.today)
        for key in ("spending_by_category", "monthly_trend", "balance_per_account"):
            json.dumps(ctx[key])  # raises TypeError if a Decimal slipped through
        self.assertIsInstance(ctx["spending_by_category"]["values"][0], float)
        self.assertIsInstance(ctx["monthly_trend"]["income"][-1], float)
        self.assertIsInstance(ctx["balance_per_account"]["values"][0], float)


@override_settings(TEMPLATES=PLACEHOLDER_TEMPLATES)
class DashboardViewTests(DashboardData):
    def setUp(self):
        self.client.force_login(self.alice)
        self.url = reverse("dashboard")

    def test_url_path(self):
        self.assertEqual(self.url, "/dashboard/")

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next=/dashboard/",
            fetch_redirect_response=False,
        )

    def test_get_only(self):
        for method in (self.client.post, self.client.put, self.client.delete):
            with self.subTest(method=method.__name__):
                self.assertEqual(method(self.url).status_code, 405)

    def test_context_contract(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for key in (
            "currency", "currencies", "month", "prev_month", "next_month",
            "summary", "spending_by_category", "monthly_trend",
            "balance_per_account",
        ):
            with self.subTest(key=key):
                self.assertIn(key, response.context)
        self.assertEqual(set(response.context["summary"]), {"income", "expense", "net"})

    def test_json_script_renders_chart_data(self):
        add(self.bank, self.food, "12", D(2026, 12, 3))
        response = self.client.get(self.url, {"month": "2026-12"})
        for script_id in ("spending", "trend", "balances"):
            self.assertContains(response, f'id="{script_id}"')
        self.assertContains(response, "Dash food")

    def test_query_params_are_used(self):
        add(self.euro, self.salary, "70", D(2026, 11, 10))
        response = self.client.get(self.url, {"currency": "EUR", "month": "2026-11"})
        ctx = response.context
        self.assertEqual(ctx["currency"], "EUR")
        self.assertEqual(ctx["month"], D(2026, 11, 1))
        self.assertEqual(ctx["summary"]["income"], Decimal("70.00"))
        self.assertEqual(ctx["balance_per_account"]["labels"], ["Euro"])
        self.assertEqual(ctx["balance_per_account"]["values"], [120.0])

    def test_invalid_params_fall_back(self):
        response = self.client.get(self.url, {"currency": "XXX", "month": "nope"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["currency"], "TND")
        self.assertEqual(
            response.context["month"], timezone.localdate().replace(day=1)
        )

    def test_other_users_data_never_shown(self):
        add(self.bobs, self.bob_salary, "9999", D(2026, 12, 5))
        response = self.client.get(self.url, {"month": "2026-12"})
        self.assertEqual(response.context["summary"]["income"], Decimal("0.00"))
        self.assertEqual(response.context["balance_per_account"]["labels"], ["Bank"])
        self.assertNotContains(response, "Bobs")

    def test_user_without_accounts(self):
        self.client.force_login(make_user("carol"))
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["currencies"], ["TND"])
        self.assertEqual(response.context["monthly_trend"]["labels"], [])
        self.assertEqual(response.context["balance_per_account"]["labels"], [])

    def test_switching_currency_changes_the_data(self):
        add(self.bank, self.salary, "10", D(2026, 12, 5))
        add(self.euro, self.salary, "7", D(2026, 12, 5))
        tnd = self.client.get(self.url, {"month": "2026-12", "currency": "TND"})
        eur = self.client.get(self.url, {"month": "2026-12", "currency": "EUR"})
        self.assertEqual(tnd.context["summary"]["income"], Decimal("10.00"))
        self.assertEqual(eur.context["summary"]["income"], Decimal("7.00"))