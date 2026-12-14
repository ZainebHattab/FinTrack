import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import ERROR, get_messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction as db_tx
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from transactions.models import Category, Transaction
from users.models import Profile
from django.contrib.auth import get_user_model
from .context_processors import alerts as alerts_processor
from .forms import GoalContributionForm, SavingsGoalForm
from .models import Alert, Budget, GoalContribution, SavingsGoal

User = get_user_model()

MONTH = datetime.date(2026, 3, 1)
IN_MONTH = datetime.date(2026, 3, 15)
OTHER_MONTH = datetime.date(2026, 4, 10)

PLACEHOLDER_TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [
                (
                    "django.template.loaders.locmem.Loader",
                    {
                        "budgets/budget_list.html": (
                            "{% for b in budgets %}"
                            "{{ b.category.name }}|{{ b.currency }}|"
                            "{{ b.limit_amount }}|{{ b.spent }}|"
                            "{{ b.remaining }}|{{ b.percent }}|"
                            "{{ b.bar_percent }}|{{ b.status }}\n"
                            "{% endfor %}"
                        ),
                        "budgets/budget_form.html": "{{ form.as_p }}",
                        "budgets/budget_confirm_delete.html": (
                            "Delete {{ budget.category.name }}?"
                        ),
                        "budgets/alert_list.html": (
                            "{% for a in alerts %}"
                            "{{ a.message }}|{{ a.threshold }}|{{ a.is_read }}\n"
                            "{% endfor %}"
                        ),
                                                "budgets/goal_list.html": (
                            "{% for g in goals %}"
                            "{{ g.name }}|{{ g.currency }}|{{ g.target_amount }}|"
                            "{{ g.saved }}|{{ g.remaining }}|{{ g.percent }}|"
                            "{{ g.bar_percent }}|{{ g.status }}\n"
                            "{% endfor %}"
                        ),
                        "budgets/goal_form.html": "{{ form.as_p }}",
                        "budgets/goal_detail.html": (
                            "{{ goal.name }}|{{ goal.saved }}|{{ goal.status }}\n"
                            "{% for c in contributions %}"
                            "{{ c.amount }}|{{ c.date|date:'Y-m-d' }}\n"
                            "{% endfor %}"
                        ),
                        "budgets/goal_confirm_delete.html": "Delete {{ goal.name }}?",
                    },
                )
            ],
        },
    }
]


def make_category(user, name, type="expense"):
    return Category.objects.create(user=user, name=name, type=type)


def make_account(user, name, currency="TND"):
    return Account.objects.create(
        user=user, name=name, type=Account.Type.BANK, currency=currency
    )


def make_tx(account, category, amount, date=IN_MONTH):
    return Transaction.objects.create(
        account=account, category=category, amount=Decimal(amount), date=date
    )


def make_budget(user, category, limit="100.00", month=MONTH, currency="TND"):
    return Budget.objects.create(
        user=user,
        category=category,
        month=month,
        currency=currency,
        limit_amount=Decimal(limit),
    )


def thresholds(budget):
    return sorted(budget.alerts.values_list("threshold", flat=True))


class BudgetTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )
        cls.bob = User.objects.create_user(
            "bob", email="bob@example.com", password="pass12345"
        )
        cls.food = make_category(cls.alice, "Zz Food")
        cls.transport = make_category(cls.alice, "Zz Transport")
        cls.salary = make_category(cls.alice, "Zz Salary", "income")
        cls.bob_food = make_category(cls.bob, "Zz Bob food")
        cls.tnd = make_account(cls.alice, "Bank TND")
        cls.eur = make_account(cls.alice, "Bank EUR", "EUR")


class BudgetModelTests(BudgetTestBase):
    def test_defaults_str_and_month_normalized(self):
        budget = make_budget(self.alice, self.food, month=datetime.date(2026, 3, 17))
        self.assertEqual(budget.month, MONTH)
        self.assertEqual(budget.currency, "TND")
        self.assertEqual(str(budget), "Zz Food 2026-03 (TND)")

    def test_spent_is_computed_not_stored(self):
        names = [f.name for f in Budget._meta.get_fields()]
        for name in ("spent", "remaining", "percent", "status"):
            self.assertNotIn(name, names)

    def test_spent_counts_only_matching_transactions(self):
        budget = make_budget(self.alice, self.food, limit="200.00")
        make_tx(self.tnd, self.food, "50.00")
        make_tx(self.tnd, self.food, "25.50", date=datetime.date(2026, 3, 31))
        make_tx(self.eur, self.food, "30.00")  # other currency
        make_tx(self.tnd, self.transport, "20.00")  # other category
        make_tx(self.tnd, self.food, "10.00", date=OTHER_MONTH)  # other month
        self.assertEqual(budget.spent, Decimal("75.50"))
        self.assertEqual(str(budget.spent), "75.50")

    def test_currency_separation(self):
        tnd_budget = make_budget(self.alice, self.food, currency="TND")
        eur_budget = make_budget(self.alice, self.food, currency="EUR")
        make_tx(self.tnd, self.food, "40.00")
        make_tx(self.eur, self.food, "7.00")
        self.assertEqual(tnd_budget.spent, Decimal("40.00"))
        self.assertEqual(eur_budget.spent, Decimal("7.00"))

    def test_spent_is_zero_without_transactions(self):
        budget = make_budget(self.alice, self.food)
        self.assertEqual(budget.spent, Decimal("0.00"))
        self.assertEqual(budget.percent, 0)
        self.assertEqual(budget.status, "ok")

    def test_remaining_percent_and_bar(self):
        budget = make_budget(self.alice, self.food, limit="200.00")
        make_tx(self.tnd, self.food, "150.00")
        self.assertEqual(budget.remaining, Decimal("50.00"))
        self.assertEqual(budget.percent, 75)
        self.assertEqual(budget.bar_percent, 75)
        make_tx(self.tnd, self.food, "100.00")
        self.assertEqual(budget.remaining, Decimal("-50.00"))
        self.assertEqual(budget.percent, 125)
        self.assertEqual(budget.bar_percent, 100)

    def test_threshold_boundaries_are_exact(self):
        budget = make_budget(self.alice, self.food, limit="100.00")
        tx = make_tx(self.tnd, self.food, "79.99")
        self.assertEqual(budget.percent, 79)
        self.assertEqual(budget.status, "ok")
        self.assertEqual(budget.reached_thresholds(), [])
        tx.amount = Decimal("80.00")
        tx.save()
        self.assertEqual(budget.status, "warning")
        self.assertEqual(budget.reached_thresholds(), [80])
        tx.amount = Decimal("99.99")
        tx.save()
        self.assertEqual(budget.status, "warning")
        tx.amount = Decimal("100.00")
        tx.save()
        self.assertEqual(budget.status, "exceeded")
        self.assertEqual(budget.reached_thresholds(), [80, 100])

    def test_unique_per_user_category_month_currency(self):
        make_budget(self.alice, self.food)
        with self.assertRaises(IntegrityError), db_tx.atomic():
            make_budget(self.alice, self.food)
        make_budget(self.alice, self.food, currency="EUR")
        make_budget(self.alice, self.food, month=OTHER_MONTH)
        make_budget(self.alice, self.transport)
        self.assertEqual(Budget.objects.count(), 4)

    def test_alert_unique_per_budget_and_threshold(self):
        budget = make_budget(self.alice, self.food)
        Alert.objects.create(budget=budget, threshold=80)
        with self.assertRaises(IntegrityError), db_tx.atomic():
            Alert.objects.create(budget=budget, threshold=80)

    def test_deleting_user_with_budgets_alerts_and_transactions(self):
        budget = make_budget(self.alice, self.food)
        make_tx(self.tnd, self.food, "120.00")
        self.assertEqual(thresholds(budget), [80, 100])
        self.alice.delete()
        self.assertEqual(Budget.objects.count(), 0)
        self.assertEqual(Alert.objects.count(), 0)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_deleting_unused_category_deletes_its_budgets(self):
        empty = make_category(self.alice, "Zz Empty")
        make_budget(self.alice, empty)
        empty.delete()
        self.assertEqual(Budget.objects.count(), 0)


class AlertSignalTests(BudgetTestBase):
    def setUp(self):
        self.budget = make_budget(self.alice, self.food, limit="100.00")

    def test_below_80_no_alert(self):
        make_tx(self.tnd, self.food, "79.00")
        self.assertEqual(thresholds(self.budget), [])

    def test_reaching_80_then_100(self):
        make_tx(self.tnd, self.food, "80.00")
        self.assertEqual(thresholds(self.budget), [80])
        make_tx(self.tnd, self.food, "20.00")
        self.assertEqual(thresholds(self.budget), [80, 100])

    def test_jump_straight_to_100_creates_both(self):
        make_tx(self.tnd, self.food, "120.00")
        self.assertEqual(thresholds(self.budget), [80, 100])

    def test_no_duplicates_when_more_transactions_follow(self):
        make_tx(self.tnd, self.food, "85.00")
        first = self.budget.alerts.get(threshold=80)
        make_tx(self.tnd, self.food, "5.00")
        self.assertEqual(self.budget.alerts.count(), 1)
        self.assertEqual(self.budget.alerts.get(threshold=80).pk, first.pk)

    def test_other_currency_account_does_not_trigger(self):
        make_tx(self.eur, self.food, "500.00")
        self.assertEqual(thresholds(self.budget), [])

    def test_other_category_or_month_does_not_trigger(self):
        make_tx(self.tnd, self.transport, "500.00")
        make_tx(self.tnd, self.food, "500.00", date=OTHER_MONTH)
        self.assertEqual(thresholds(self.budget), [])

    def test_edit_amount_down_removes_alerts(self):
        tx = make_tx(self.tnd, self.food, "120.00")
        tx.amount = Decimal("10.00")
        tx.save()
        self.assertEqual(thresholds(self.budget), [])

    def test_edit_amount_up_creates_alerts(self):
        tx = make_tx(self.tnd, self.food, "10.00")
        self.assertEqual(thresholds(self.budget), [])
        tx.amount = Decimal("100.00")
        tx.save()
        self.assertEqual(thresholds(self.budget), [80, 100])

    def test_edit_partially_down_keeps_only_80(self):
        tx = make_tx(self.tnd, self.food, "120.00")
        tx.amount = Decimal("90.00")
        tx.save()
        self.assertEqual(thresholds(self.budget), [80])

    def test_edit_category_moves_alerts_between_budgets(self):
        other = make_budget(self.alice, self.transport, limit="100.00")
        tx = make_tx(self.tnd, self.food, "90.00")
        self.assertEqual(thresholds(self.budget), [80])
        tx.category = self.transport
        tx.save()
        self.assertEqual(thresholds(self.budget), [])
        self.assertEqual(thresholds(other), [80])

    def test_edit_date_to_other_month_removes_alerts(self):
        tx = make_tx(self.tnd, self.food, "90.00")
        tx.date = OTHER_MONTH
        tx.save()
        self.assertEqual(thresholds(self.budget), [])

    def test_edit_account_to_other_currency_removes_alerts(self):
        tx = make_tx(self.tnd, self.food, "90.00")
        tx.account = self.eur
        tx.save()
        self.assertEqual(thresholds(self.budget), [])

    def test_delete_transaction_removes_alerts(self):
        make_tx(self.tnd, self.food, "70.00")
        big = make_tx(self.tnd, self.food, "40.00")
        self.assertEqual(thresholds(self.budget), [80, 100])
        big.delete()
        self.assertEqual(thresholds(self.budget), [])

    def test_delete_keeps_alerts_still_reached(self):
        make_tx(self.tnd, self.food, "85.00")
        small = make_tx(self.tnd, self.food, "20.00")
        small.delete()
        self.assertEqual(thresholds(self.budget), [80])

    def test_crossing_again_creates_a_new_unread_alert(self):
        tx = make_tx(self.tnd, self.food, "85.00")
        self.budget.alerts.update(is_read=True)
        tx.delete()
        self.assertEqual(thresholds(self.budget), [])
        make_tx(self.tnd, self.food, "85.00")
        alert = self.budget.alerts.get(threshold=80)
        self.assertFalse(alert.is_read)

    def test_new_budget_over_existing_transactions_gets_alerts(self):
        make_tx(self.tnd, self.transport, "90.00")
        budget = make_budget(self.alice, self.transport, limit="100.00")
        self.assertEqual(thresholds(budget), [80])

    def test_changing_the_limit_resyncs_alerts(self):
        make_tx(self.tnd, self.food, "90.00")
        self.assertEqual(thresholds(self.budget), [80])
        self.budget.limit_amount = Decimal("1000.00")
        self.budget.save()
        self.assertEqual(thresholds(self.budget), [])
        self.budget.limit_amount = Decimal("50.00")
        self.budget.save()
        self.assertEqual(thresholds(self.budget), [80, 100])

    def test_changing_account_currency_resyncs_alerts(self):
        make_tx(self.tnd, self.food, "90.00")
        self.assertEqual(thresholds(self.budget), [80])
        self.tnd.currency = "EUR"
        self.tnd.save()
        self.assertEqual(thresholds(self.budget), [])

    def test_deleting_account_removes_alerts(self):
        make_tx(self.tnd, self.food, "120.00")
        self.tnd.delete()
        self.assertEqual(thresholds(self.budget), [])

    def test_alerts_do_not_leak_to_other_users_budgets(self):
        bob_account = make_account(self.bob, "Bob bank")
        bob_budget = make_budget(self.bob, self.bob_food, limit="100.00")
        make_tx(bob_account, self.bob_food, "90.00")
        self.assertEqual(thresholds(bob_budget), [80])
        self.assertEqual(thresholds(self.budget), [])


@override_settings(TEMPLATES=PLACEHOLDER_TEMPLATES)
class BudgetViewTestBase(BudgetTestBase):
    def setUp(self):
        self.client.force_login(self.alice)

    def messages_of(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]

    def valid_data(self, **overrides):
        data = {
            "category": self.food.pk,
            "month": "2026-03",
            "currency": "TND",
            "limit_amount": "300.00",
        }
        data.update(overrides)
        return data


class LoginRequiredTests(BudgetViewTestBase):
    def test_every_page_requires_login(self):
        budget = make_budget(self.alice, self.food)
        alert = Alert.objects.create(budget=budget, threshold=80)
        urls = [
            reverse("budget_list"),
            reverse("budget_create"),
            reverse("budget_update", args=[budget.pk]),
            reverse("budget_delete", args=[budget.pk]),
            reverse("alert_list"),
            reverse("alert_mark_read", args=[alert.pk]),
            reverse("alert_mark_all_read"),
        ]
        self.client.logout()
        for url in urls:
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    response = method(url)
                    self.assertRedirects(
                        response,
                        f"{reverse('login')}?next={url}",
                        fetch_redirect_response=False,
                    )
        self.assertTrue(Budget.objects.filter(pk=budget.pk).exists())
        alert.refresh_from_db()
        self.assertFalse(alert.is_read)


class BudgetListTests(BudgetViewTestBase):
    def test_lists_only_own_budgets_of_the_month_ordered_by_category(self):
        make_budget(self.alice, self.transport)
        make_budget(self.alice, self.food)
        make_budget(self.alice, self.food, month=OTHER_MONTH, currency="EUR")
        make_budget(self.bob, self.bob_food)
        response = self.client.get(reverse("budget_list"), {"month": "2026-03"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [b.category.name for b in response.context["budgets"]],
            ["Zz Food", "Zz Transport"],
        )
        self.assertNotContains(response, "Zz Bob food")

    def test_month_context_and_navigation(self):
        response = self.client.get(reverse("budget_list"), {"month": "2026-01"})
        self.assertEqual(response.context["month"], datetime.date(2026, 1, 1))
        self.assertEqual(response.context["prev_month"], "2025-12")
        self.assertEqual(response.context["next_month"], "2026-02")

    def test_default_and_invalid_month_fall_back_to_current_month(self):
        current = timezone.localdate().replace(day=1)
        for params in ({}, {"month": "garbage"}, {"month": "2026-13"}):
            with self.subTest(params=params):
                response = self.client.get(reverse("budget_list"), params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["month"], current)

    def test_shows_spent_remaining_percent_and_status(self):
        make_budget(self.alice, self.food, limit="200.00")
        make_tx(self.tnd, self.food, "150.00")
        response = self.client.get(reverse("budget_list"), {"month": "2026-03"})
        self.assertContains(response, "Zz Food|TND|200.00|150.00|50.00|75|75|ok")

    def test_shows_exceeded_budget(self):
        make_budget(self.alice, self.food, limit="100.00")
        make_tx(self.tnd, self.food, "130.00")
        response = self.client.get(reverse("budget_list"), {"month": "2026-03"})
        self.assertContains(
            response, "Zz Food|TND|100.00|130.00|-30.00|130|100|exceeded"
        )


class BudgetCreateTests(BudgetViewTestBase):
    def test_get_context(self):
        response = self.client.get(reverse("budget_create"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("form", response.context)
        self.assertIsNone(response.context["budget"])

    def test_currency_defaults_to_profile_currency(self):
        Profile.objects.filter(user=self.alice).update(currency="EUR")
        response = self.client.get(reverse("budget_create"))
        self.assertEqual(response.context["form"].initial["currency"], "EUR")

    def test_category_choices_are_own_expense_categories_only(self):
        response = self.client.get(reverse("budget_create"))
        queryset = response.context["form"].fields["category"].queryset
        self.assertIn(self.food, queryset)
        self.assertNotIn(self.salary, queryset)
        self.assertNotIn(self.bob_food, queryset)

    def test_post_creates_budget_for_current_user(self):
        response = self.client.post(reverse("budget_create"), self.valid_data())
        self.assertRedirects(
            response, reverse("budget_list"), fetch_redirect_response=False
        )
        budget = Budget.objects.get()
        self.assertEqual(budget.user, self.alice)
        self.assertEqual(budget.category, self.food)
        self.assertEqual(budget.month, MONTH)
        self.assertEqual(budget.limit_amount, Decimal("300.00"))
        self.assertEqual(self.messages_of(response), ["Budget created."])

    def test_user_cannot_be_set_from_post(self):
        self.client.post(reverse("budget_create"), self.valid_data(user=self.bob.pk))
        self.assertEqual(Budget.objects.get().user, self.alice)

    def test_creating_over_existing_spending_raises_alerts(self):
        make_tx(self.tnd, self.food, "290.00")
        self.client.post(reverse("budget_create"), self.valid_data())
        self.assertEqual(thresholds(Budget.objects.get()), [80])

    def test_other_users_category_rejected(self):
        response = self.client.post(
            reverse("budget_create"), self.valid_data(category=self.bob_food.pk)
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("category", response.context["form"].errors)
        self.assertEqual(Budget.objects.count(), 0)

    def test_income_category_rejected(self):
        response = self.client.post(
            reverse("budget_create"), self.valid_data(category=self.salary.pk)
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("category", response.context["form"].errors)
        self.assertEqual(Budget.objects.count(), 0)

    def test_invalid_data_shows_errors_and_creates_nothing(self):
        cases = {
            "category": {"category": ""},
            "month": {"month": "2026-13"},
            "currency": {"currency": "GBP"},
            "limit_amount": {"limit_amount": "abc"},
        }
        cases["month"] = {"month": "March"}
        for field, override in cases.items():
            with self.subTest(field=field):
                response = self.client.post(
                    reverse("budget_create"), self.valid_data(**override)
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        for bad_limit in ("0", "-5"):
            with self.subTest(limit=bad_limit):
                response = self.client.post(
                    reverse("budget_create"),
                    self.valid_data(limit_amount=bad_limit),
                )
                self.assertIn("limit_amount", response.context["form"].errors)
        self.assertEqual(Budget.objects.count(), 0)

    def test_duplicate_rejected_with_non_field_error(self):
        make_budget(self.alice, self.food)
        response = self.client.post(reverse("budget_create"), self.valid_data())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(Budget.objects.count(), 1)

    def test_same_category_and_month_in_another_currency_allowed(self):
        make_budget(self.alice, self.food)
        response = self.client.post(
            reverse("budget_create"), self.valid_data(currency="EUR")
        )
        self.assertRedirects(
            response, reverse("budget_list"), fetch_redirect_response=False
        )
        self.assertEqual(Budget.objects.count(), 2)


class BudgetUpdateTests(BudgetViewTestBase):
    def setUp(self):
        super().setUp()
        self.budget = make_budget(self.alice, self.food, limit="100.00")
        self.url = reverse("budget_update", args=[self.budget.pk])

    def test_get_context(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["budget"], self.budget)
        self.assertIn("form", response.context)

    def test_post_updates_budget_and_resyncs_alerts(self):
        make_tx(self.tnd, self.transport, "90.00")
        response = self.client.post(
            self.url,
            self.valid_data(
                category=self.transport.pk, month="2026-03", limit_amount="100.00"
            ),
        )
        self.assertRedirects(
            response, reverse("budget_list"), fetch_redirect_response=False
        )
        self.budget.refresh_from_db()
        self.assertEqual(self.budget.category, self.transport)
        self.assertEqual(thresholds(self.budget), [80])
        self.assertEqual(self.messages_of(response), ["Budget updated."])

    def test_saving_unchanged_data_is_not_a_duplicate(self):
        response = self.client.post(self.url, self.valid_data(limit_amount="100.00"))
        self.assertRedirects(
            response, reverse("budget_list"), fetch_redirect_response=False
        )

    def test_cannot_switch_to_other_users_or_income_category(self):
        for category in (self.bob_food, self.salary):
            with self.subTest(category=category.name):
                response = self.client.post(
                    self.url, self.valid_data(category=category.pk)
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("category", response.context["form"].errors)
        self.budget.refresh_from_db()
        self.assertEqual(self.budget.category, self.food)

    def test_invalid_post_keeps_data(self):
        response = self.client.post(self.url, self.valid_data(limit_amount="0"))
        self.assertEqual(response.status_code, 200)
        self.budget.refresh_from_db()
        self.assertEqual(self.budget.limit_amount, Decimal("100.00"))

    def test_other_users_budget_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        response = self.client.post(self.url, self.valid_data(limit_amount="1.00"))
        self.assertEqual(response.status_code, 404)
        self.budget.refresh_from_db()
        self.assertEqual(self.budget.limit_amount, Decimal("100.00"))

    def test_missing_budget_is_404(self):
        response = self.client.get(reverse("budget_update", args=[999999]))
        self.assertEqual(response.status_code, 404)


class BudgetDeleteTests(BudgetViewTestBase):
    def setUp(self):
        super().setUp()
        self.budget = make_budget(self.alice, self.food)
        self.url = reverse("budget_delete", args=[self.budget.pk])

    def test_get_shows_confirmation_and_deletes_nothing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["budget"], self.budget)
        self.assertTrue(Budget.objects.filter(pk=self.budget.pk).exists())

    def test_post_deletes_budget_and_its_alerts(self):
        make_tx(self.tnd, self.food, "120.00")
        self.assertEqual(Alert.objects.count(), 2)
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("budget_list"), fetch_redirect_response=False
        )
        self.assertFalse(Budget.objects.filter(pk=self.budget.pk).exists())
        self.assertEqual(Alert.objects.count(), 0)
        self.assertEqual(self.messages_of(response), ["Budget deleted."])

    def test_other_users_budget_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(Budget.objects.filter(pk=self.budget.pk).exists())


class AlertViewTests(BudgetViewTestBase):
    def setUp(self):
        super().setUp()
        self.budget = make_budget(self.alice, self.food, limit="100.00")
        self.alert = Alert.objects.create(budget=self.budget, threshold=80)
        bob_budget = make_budget(self.bob, self.bob_food)
        self.bob_alert = Alert.objects.create(budget=bob_budget, threshold=80)

    def test_list_only_own_alerts_with_message(self):
        response = self.client.get(reverse("alert_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["alerts"]), [self.alert])
        self.assertContains(
            response,
            "Zz Food: 80% of your 100.00 TND budget for March 2026 reached.|80|False",
        )
        self.assertNotContains(response, "Zz Bob food")

    def test_list_is_newest_first(self):
        newer = Alert.objects.create(budget=self.budget, threshold=100)
        response = self.client.get(reverse("alert_list"))
        self.assertEqual(list(response.context["alerts"]), [newer, self.alert])

    def test_mark_read(self):
        response = self.client.post(reverse("alert_mark_read", args=[self.alert.pk]))
        self.assertRedirects(
            response, reverse("alert_list"), fetch_redirect_response=False
        )
        self.alert.refresh_from_db()
        self.assertTrue(self.alert.is_read)

    def test_mark_read_refuses_get(self):
        response = self.client.get(reverse("alert_mark_read", args=[self.alert.pk]))
        self.assertEqual(response.status_code, 405)
        self.alert.refresh_from_db()
        self.assertFalse(self.alert.is_read)

    def test_mark_read_other_users_alert_is_404(self):
        response = self.client.post(
            reverse("alert_mark_read", args=[self.bob_alert.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.bob_alert.refresh_from_db()
        self.assertFalse(self.bob_alert.is_read)

    def test_mark_all_read_only_touches_own_alerts(self):
        Alert.objects.create(budget=self.budget, threshold=100)
        response = self.client.post(reverse("alert_mark_all_read"))
        self.assertRedirects(
            response, reverse("alert_list"), fetch_redirect_response=False
        )
        self.assertFalse(
            Alert.objects.filter(budget__user=self.alice, is_read=False).exists()
        )
        self.bob_alert.refresh_from_db()
        self.assertFalse(self.bob_alert.is_read)

    def test_mark_all_read_refuses_get(self):
        response = self.client.get(reverse("alert_mark_all_read"))
        self.assertEqual(response.status_code, 405)


class UnreadAlertsContextProcessorTests(BudgetTestBase):
    def test_counts_only_own_unread_alerts(self):
        budget = make_budget(self.alice, self.food)
        Alert.objects.create(budget=budget, threshold=80)
        Alert.objects.create(budget=budget, threshold=100, is_read=True)
        bob_budget = make_budget(self.bob, self.bob_food)
        Alert.objects.create(budget=bob_budget, threshold=80)
        request = RequestFactory().get("/")
        request.user = self.alice
        self.assertEqual(alerts_processor(request), {"unread_alerts_count": 1})

    def test_anonymous_user_gets_zero(self):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        self.assertEqual(alerts_processor(request), {"unread_alerts_count": 0})

# ------------------------------------------------------------ savings goals


def make_goal(user, name="Laptop", target="1000.00", currency="TND", deadline=None):
    return SavingsGoal.objects.create(
        user=user,
        name=name,
        target_amount=Decimal(target),
        currency=currency,
        deadline=deadline,
    )


def make_contribution(goal, amount, date=IN_MONTH):
    return GoalContribution.objects.create(
        goal=goal, amount=Decimal(amount), date=date
    )


def days_from_today(days):
    return timezone.localdate() + datetime.timedelta(days=days)


class SavingsGoalModelTests(BudgetTestBase):
    def test_defaults_and_str(self):
        goal = make_goal(self.alice)
        self.assertEqual(goal.currency, "TND")
        self.assertIsNone(goal.deadline)
        self.assertEqual(str(goal), "Laptop (TND)")

    def test_progress_is_computed_not_stored(self):
        names = [f.name for f in SavingsGoal._meta.get_fields()]
        for name in ("saved", "remaining", "percent", "bar_percent", "status"):
            self.assertNotIn(name, names)

    def test_no_contributions(self):
        goal = make_goal(self.alice)
        self.assertEqual(goal.saved, Decimal("0.00"))
        self.assertEqual(goal.remaining, Decimal("1000.00"))
        self.assertEqual(goal.percent, 0)
        self.assertEqual(goal.status, "in_progress")

    def test_saved_sums_contributions_of_this_goal_only(self):
        goal = make_goal(self.alice)
        other = make_goal(self.alice, name="Trip")
        make_contribution(goal, "250.00")
        make_contribution(goal, "100.50")
        make_contribution(other, "999.00")
        self.assertEqual(goal.saved, Decimal("350.50"))
        self.assertEqual(str(goal.saved), "350.50")
        self.assertEqual(goal.remaining, Decimal("649.50"))
        self.assertEqual(other.saved, Decimal("999.00"))

    def test_percent_rounds_down_and_bar_is_capped(self):
        goal = make_goal(self.alice, target="300.00")
        make_contribution(goal, "100.00")
        self.assertEqual(goal.percent, 33)
        self.assertEqual(goal.bar_percent, 33)
        make_contribution(goal, "260.00")
        self.assertEqual(goal.percent, 120)
        self.assertEqual(goal.bar_percent, 100)

    def test_remaining_is_never_negative(self):
        goal = make_goal(self.alice, target="100.00")
        make_contribution(goal, "130.00")
        self.assertEqual(goal.remaining, Decimal("0.00"))

    def test_achieved_boundary_is_exact(self):
        goal = make_goal(self.alice, target="300.00")
        make_contribution(goal, "299.99")
        self.assertEqual(goal.percent, 99)
        self.assertEqual(goal.remaining, Decimal("0.01"))
        self.assertEqual(goal.status, "in_progress")
        make_contribution(goal, "0.01")
        self.assertEqual(goal.percent, 100)
        self.assertEqual(goal.status, "achieved")

    def test_overdue_only_when_deadline_passed_and_not_achieved(self):
        goal = make_goal(self.alice, deadline=days_from_today(-1))
        self.assertEqual(goal.status, "overdue")
        make_contribution(goal, "1000.00")
        self.assertEqual(goal.status, "achieved")  # achieved beats overdue

    def test_deadline_today_or_later_is_not_overdue(self):
        self.assertEqual(
            make_goal(self.alice, "A", deadline=days_from_today(0)).status,
            "in_progress",
        )
        self.assertEqual(
            make_goal(self.alice, "B", deadline=days_from_today(30)).status,
            "in_progress",
        )

    def test_validation(self):
        for bad in ("0", "0.00", "-5"):
            with self.subTest(target=bad):
                goal = SavingsGoal(
                    user=self.alice, name="X", target_amount=Decimal(bad)
                )
                with self.assertRaises(ValidationError):
                    goal.full_clean()
        SavingsGoal(
            user=self.alice, name="X", target_amount=Decimal("0.01")
        ).full_clean()
        for bad in ("0", "-5"):
            with self.subTest(amount=bad):
                contribution = GoalContribution(
                    goal=make_goal(self.alice), amount=Decimal(bad)
                )
                with self.assertRaises(ValidationError):
                    contribution.full_clean()

    def test_ordering(self):
        b = make_goal(self.alice, name="B goal")
        a = make_goal(self.alice, name="A goal")
        self.assertEqual(list(self.alice.goals.all()), [a, b])
        old = make_contribution(a, "1.00", date=datetime.date(2026, 1, 1))
        new = make_contribution(a, "1.00", date=datetime.date(2026, 3, 1))
        mid = make_contribution(a, "1.00", date=datetime.date(2026, 2, 1))
        self.assertEqual(list(a.contributions.all()), [new, mid, old])

    def test_deleting_goal_deletes_its_contributions(self):
        goal = make_goal(self.alice)
        other = make_goal(self.alice, name="Trip")
        make_contribution(goal, "10.00")
        kept = make_contribution(other, "5.00")
        goal.delete()
        self.assertEqual(list(GoalContribution.objects.all()), [kept])

    def test_deleting_user_with_everything_works(self):
        goal = make_goal(self.alice)
        make_contribution(goal, "10.00")
        make_budget(self.alice, self.food)
        make_tx(self.tnd, self.food, "120.00")
        bob_goal = make_goal(self.bob)
        self.alice.delete()
        self.assertEqual(list(SavingsGoal.objects.all()), [bob_goal])
        self.assertEqual(GoalContribution.objects.count(), 0)
        self.assertEqual(Budget.objects.count(), 0)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_goals_do_not_touch_balances_or_alerts(self):
        budget = make_budget(self.alice, self.food, limit="100.00")
        goal = make_goal(self.alice, currency="EUR")
        make_contribution(goal, "5000.00")
        self.assertEqual(Alert.objects.count(), 0)
        self.assertEqual(self.tnd.balance, Decimal("0.00"))
        make_tx(self.tnd, self.food, "90.00")
        self.assertEqual(thresholds(budget), [80])
        self.assertEqual(goal.saved, Decimal("5000.00"))  # transactions don't count


class SavingsGoalFormTests(BudgetTestBase):
    def data(self, **overrides):
        data = {
            "name": "Trip",
            "currency": "TND",
            "target_amount": "500.00",
            "deadline": "",
        }
        data.update(overrides)
        return data

    def test_user_is_required(self):
        with self.assertRaises(TypeError):
            SavingsGoalForm()

    def test_currency_defaults_to_profile_currency_on_create_only(self):
        Profile.objects.filter(user=self.alice).update(currency="EUR")
        user = User.objects.get(pk=self.alice.pk)  # fresh, no cached profile
        self.assertEqual(SavingsGoalForm(user=user).initial["currency"], "EUR")
        goal = make_goal(user, currency="USD")
        form = SavingsGoalForm(instance=goal, user=user)
        self.assertEqual(form.initial["currency"], "USD")

    def test_deadline_is_optional_and_can_be_today_or_later(self):
        for deadline in ("", days_from_today(0).isoformat(), days_from_today(30).isoformat()):
            with self.subTest(deadline=deadline):
                form = SavingsGoalForm(self.data(deadline=deadline), user=self.alice)
                self.assertTrue(form.is_valid(), form.errors)

    def test_past_deadline_rejected_on_create(self):
        form = SavingsGoalForm(
            self.data(deadline=days_from_today(-1).isoformat()), user=self.alice
        )
        self.assertFalse(form.is_valid())
        self.assertIn("deadline", form.errors)

    def test_old_goal_can_be_edited_if_deadline_is_unchanged(self):
        past = days_from_today(-10)
        goal = make_goal(self.alice, deadline=past)
        data = self.data(
            name="Renamed", target_amount="1000.00", deadline=past.isoformat()
        )
        form = SavingsGoalForm(data, instance=goal, user=self.alice)
        self.assertTrue(form.is_valid(), form.errors)

    def test_changing_to_another_past_deadline_is_rejected(self):
        goal = make_goal(self.alice, deadline=days_from_today(-10))
        data = self.data(
            target_amount="1000.00", deadline=days_from_today(-5).isoformat()
        )
        form = SavingsGoalForm(data, instance=goal, user=self.alice)
        self.assertFalse(form.is_valid())
        self.assertIn("deadline", form.errors)

    def test_deadline_can_be_cleared_on_edit(self):
        goal = make_goal(self.alice, deadline=days_from_today(-10))
        form = SavingsGoalForm(
            self.data(target_amount="1000.00", deadline=""),
            instance=goal,
            user=self.alice,
        )
        self.assertTrue(form.is_valid(), form.errors)


class GoalContributionFormTests(BudgetTestBase):
    def test_fields_and_validation(self):
        self.assertEqual(list(GoalContributionForm().fields), ["amount", "date"])
        self.assertTrue(
            GoalContributionForm({"amount": "10.00", "date": "2026-03-15"}).is_valid()
        )
        for data in (
            {"amount": "0", "date": "2026-03-15"},
            {"amount": "-1", "date": "2026-03-15"},
            {"amount": "abc", "date": "2026-03-15"},
            {"amount": "1.234", "date": "2026-03-15"},
            {"amount": "10", "date": ""},
            {"amount": "10", "date": "2026-13-45"},
        ):
            with self.subTest(data=data):
                self.assertFalse(GoalContributionForm(data).is_valid())


class GoalViewTestBase(BudgetViewTestBase):
    def goal_data(self, **overrides):
        data = {
            "name": "Laptop",
            "currency": "TND",
            "target_amount": "1000.00",
            "deadline": days_from_today(30).isoformat(),
        }
        data.update(overrides)
        return data


class GoalLoginRequiredTests(GoalViewTestBase):
    def test_every_page_requires_login(self):
        goal = make_goal(self.alice)
        contribution = make_contribution(goal, "50.00")
        urls = [
            reverse("goal_list"),
            reverse("goal_create"),
            reverse("goal_detail", args=[goal.pk]),
            reverse("goal_update", args=[goal.pk]),
            reverse("goal_delete", args=[goal.pk]),
            reverse("goal_contribute", args=[goal.pk]),
            reverse("contribution_delete", args=[contribution.pk]),
        ]
        self.client.logout()
        for url in urls:
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    response = method(url)
                    self.assertRedirects(
                        response,
                        f"{reverse('login')}?next={url}",
                        fetch_redirect_response=False,
                    )
        self.assertEqual(SavingsGoal.objects.count(), 1)
        self.assertEqual(GoalContribution.objects.count(), 1)


class GoalListTests(GoalViewTestBase):
    def test_lists_only_own_goals_ordered_by_name(self):
        make_goal(self.alice, name="B goal")
        make_goal(self.alice, name="A goal")
        make_goal(self.bob, name="Bobs goal")
        response = self.client.get(reverse("goal_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [g.name for g in response.context["goals"]], ["A goal", "B goal"]
        )
        self.assertNotContains(response, "Bobs goal")

    def test_shows_computed_values(self):
        goal = make_goal(self.alice, target="200.00")
        make_contribution(goal, "150.00")
        response = self.client.get(reverse("goal_list"))
        self.assertContains(response, "Laptop|TND|200.00|150.00|50.00|75|75|in_progress")

    def test_empty_list(self):
        response = self.client.get(reverse("goal_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["goals"]), 0)


class GoalDetailTests(GoalViewTestBase):
    def setUp(self):
        super().setUp()
        self.goal = make_goal(self.alice)
        self.url = reverse("goal_detail", args=[self.goal.pk])

    def test_context(self):
        old = make_contribution(self.goal, "100.00", date=datetime.date(2026, 3, 2))
        new = make_contribution(self.goal, "250.00", date=datetime.date(2026, 3, 9))
        make_contribution(make_goal(self.alice, name="Trip"), "999.00")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["goal"], self.goal)
        self.assertEqual(list(response.context["contributions"]), [new, old])
        self.assertIsInstance(response.context["form"], GoalContributionForm)
        self.assertFalse(response.context["form"].is_bound)
        self.assertEqual(
            response.context["form"]["date"].value(), timezone.localdate()
        )
        self.assertContains(response, "Laptop|350.00|in_progress")
        self.assertContains(response, "250.00|2026-03-09")

    def test_other_users_goal_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_missing_goal_is_404(self):
        response = self.client.get(reverse("goal_detail", args=[999999]))
        self.assertEqual(response.status_code, 404)


class GoalCreateTests(GoalViewTestBase):
    def test_get_context(self):
        response = self.client.get(reverse("goal_create"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("form", response.context)
        self.assertIsNone(response.context["goal"])

    def test_currency_defaults_to_profile_currency(self):
        Profile.objects.filter(user=self.alice).update(currency="EUR")
        response = self.client.get(reverse("goal_create"))
        self.assertEqual(response.context["form"].initial["currency"], "EUR")

    def test_post_creates_goal_for_current_user(self):
        response = self.client.post(reverse("goal_create"), self.goal_data())
        self.assertRedirects(
            response, reverse("goal_list"), fetch_redirect_response=False
        )
        goal = SavingsGoal.objects.get()
        self.assertEqual(goal.user, self.alice)
        self.assertEqual(goal.name, "Laptop")
        self.assertEqual(goal.target_amount, Decimal("1000.00"))
        self.assertEqual(goal.deadline, days_from_today(30))
        self.assertEqual(self.messages_of(response), ["Goal created."])

    def test_user_cannot_be_set_from_post(self):
        self.client.post(reverse("goal_create"), self.goal_data(user=self.bob.pk))
        self.assertEqual(SavingsGoal.objects.get().user, self.alice)

    def test_deadline_is_optional(self):
        response = self.client.post(
            reverse("goal_create"), self.goal_data(deadline="")
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(SavingsGoal.objects.get().deadline)

    def test_invalid_data_shows_errors_and_creates_nothing(self):
        cases = {
            "name": [{"name": ""}, {"name": "x" * 101}],
            "currency": [{"currency": "GBP"}],
            "target_amount": [
                {"target_amount": "0"},
                {"target_amount": "-5"},
                {"target_amount": "abc"},
                {"target_amount": ""},
                {"target_amount": "1.234"},
            ],
            "deadline": [
                {"deadline": days_from_today(-1).isoformat()},
                {"deadline": "2026-13-45"},
            ],
        }
        for field, overrides in cases.items():
            for override in overrides:
                with self.subTest(field=field, override=override):
                    response = self.client.post(
                        reverse("goal_create"), self.goal_data(**override)
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(field, response.context["form"].errors)
        self.assertEqual(SavingsGoal.objects.count(), 0)


class GoalUpdateTests(GoalViewTestBase):
    def setUp(self):
        super().setUp()
        self.goal = make_goal(self.alice, name="Old")
        self.url = reverse("goal_update", args=[self.goal.pk])

    def test_get_context(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["goal"], self.goal)
        self.assertIn("form", response.context)

    def test_post_updates_goal(self):
        response = self.client.post(
            self.url,
            self.goal_data(name="New", currency="EUR", target_amount="500.00"),
        )
        self.assertRedirects(
            response, reverse("goal_list"), fetch_redirect_response=False
        )
        self.goal.refresh_from_db()
        self.assertEqual(self.goal.name, "New")
        self.assertEqual(self.goal.currency, "EUR")
        self.assertEqual(self.goal.target_amount, Decimal("500.00"))
        self.assertEqual(self.messages_of(response), ["Goal updated."])

    def test_old_goal_with_unchanged_past_deadline_can_be_edited(self):
        past = days_from_today(-10)
        goal = make_goal(self.alice, name="Late", deadline=past)
        response = self.client.post(
            reverse("goal_update", args=[goal.pk]),
            self.goal_data(name="Late 2", deadline=past.isoformat()),
        )
        self.assertRedirects(
            response, reverse("goal_list"), fetch_redirect_response=False
        )

    def test_changing_to_a_past_deadline_is_rejected(self):
        response = self.client.post(
            self.url, self.goal_data(deadline=days_from_today(-1).isoformat())
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("deadline", response.context["form"].errors)

    def test_invalid_post_keeps_data(self):
        response = self.client.post(self.url, self.goal_data(target_amount="0"))
        self.assertEqual(response.status_code, 200)
        self.goal.refresh_from_db()
        self.assertEqual(self.goal.target_amount, Decimal("1000.00"))

    def test_other_users_goal_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        response = self.client.post(self.url, self.goal_data(name="Hacked"))
        self.assertEqual(response.status_code, 404)
        self.goal.refresh_from_db()
        self.assertEqual(self.goal.name, "Old")

    def test_missing_goal_is_404(self):
        response = self.client.get(reverse("goal_update", args=[999999]))
        self.assertEqual(response.status_code, 404)


class GoalDeleteTests(GoalViewTestBase):
    def setUp(self):
        super().setUp()
        self.goal = make_goal(self.alice)
        self.url = reverse("goal_delete", args=[self.goal.pk])

    def test_get_shows_confirmation_and_deletes_nothing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["goal"], self.goal)
        self.assertTrue(SavingsGoal.objects.filter(pk=self.goal.pk).exists())

    def test_post_deletes_goal_and_its_contributions(self):
        make_contribution(self.goal, "10.00")
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("goal_list"), fetch_redirect_response=False
        )
        self.assertFalse(SavingsGoal.objects.filter(pk=self.goal.pk).exists())
        self.assertEqual(GoalContribution.objects.count(), 0)
        self.assertEqual(self.messages_of(response), ["Goal deleted."])

    def test_other_users_goal_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(SavingsGoal.objects.filter(pk=self.goal.pk).exists())


class GoalContributeTests(GoalViewTestBase):
    def setUp(self):
        super().setUp()
        self.goal = make_goal(self.alice)
        self.url = reverse("goal_contribute", args=[self.goal.pk])
        self.detail = reverse("goal_detail", args=[self.goal.pk])

    def data(self, **overrides):
        data = {"amount": "25.00", "date": "2026-03-15"}
        data.update(overrides)
        return data

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_post_adds_contribution(self):
        response = self.client.post(self.url, self.data())
        self.assertRedirects(response, self.detail, fetch_redirect_response=False)
        contribution = GoalContribution.objects.get()
        self.assertEqual(contribution.goal, self.goal)
        self.assertEqual(contribution.amount, Decimal("25.00"))
        self.assertEqual(contribution.date, datetime.date(2026, 3, 15))
        self.assertEqual(self.messages_of(response), ["Contribution added."])
        self.assertEqual(self.goal.saved, Decimal("25.00"))

    def test_goal_cannot_be_set_from_post(self):
        other = make_goal(self.alice, name="Trip")
        self.client.post(self.url, self.data(goal=other.pk))
        self.assertEqual(GoalContribution.objects.get().goal, self.goal)

    def test_contribution_can_exceed_target(self):
        self.client.post(self.url, self.data(amount="1200.00"))
        self.assertEqual(self.goal.status, "achieved")
        self.assertEqual(self.goal.remaining, Decimal("0.00"))

    def test_invalid_data_redirects_with_error_and_creates_nothing(self):
        cases = [
            {"amount": "0"},
            {"amount": "-1"},
            {"amount": "abc"},
            {"amount": ""},
            {"amount": "1.234"},
            {"date": ""},
            {"date": "2026-13-45"},
        ]
        for override in cases:
            with self.subTest(override=override):
                response = self.client.post(self.url, self.data(**override))
                self.assertRedirects(
                    response, self.detail, fetch_redirect_response=False
                )
                last = list(get_messages(response.wsgi_request))[-1]
                self.assertEqual(last.level, ERROR)
                self.assertNotEqual(str(last), "Contribution added.")
        self.assertEqual(GoalContribution.objects.count(), 0)

    def test_other_users_goal_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.post(self.url, self.data()).status_code, 404)
        self.assertEqual(GoalContribution.objects.count(), 0)


class ContributionDeleteTests(GoalViewTestBase):
    def setUp(self):
        super().setUp()
        self.goal = make_goal(self.alice)
        self.contribution = make_contribution(self.goal, "40.00")
        self.url = reverse("contribution_delete", args=[self.contribution.pk])

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertTrue(
            GoalContribution.objects.filter(pk=self.contribution.pk).exists()
        )

    def test_post_deletes_contribution_and_progress_follows(self):
        make_contribution(self.goal, "10.00")
        self.assertEqual(self.goal.saved, Decimal("50.00"))
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            reverse("goal_detail", args=[self.goal.pk]),
            fetch_redirect_response=False,
        )
        self.assertFalse(
            GoalContribution.objects.filter(pk=self.contribution.pk).exists()
        )
        self.assertEqual(self.messages_of(response), ["Contribution deleted."])
        self.assertEqual(self.goal.saved, Decimal("10.00"))

    def test_other_users_contribution_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(
            GoalContribution.objects.filter(pk=self.contribution.pk).exists()
        )

    def test_missing_contribution_is_404(self):
        response = self.client.post(reverse("contribution_delete", args=[999999]))
        self.assertEqual(response.status_code, 404)

MONTH_TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [
                (
                    "django.template.loaders.locmem.Loader",
                    {
                        "budgets/budget_list.html": (
                            "{{ prev_month }} {{ next_month }}"
                        ),
                    },
                )
            ],
        },
    }
]


@override_settings(TEMPLATES=MONTH_TEMPLATES)
class BudgetListMonthBoundaryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            "zed", "zed@example.com", "pass12345"
        )

    def setUp(self):
        self.client.force_login(self.user)

    def test_out_of_range_or_invalid_month_falls_back_to_current_month(self):
        current = timezone.localdate().replace(day=1)
        for value in ("9999-12", "0001-01", "0000-01", "2026-13", "abc", ""):
            with self.subTest(month=value):
                response = self.client.get(reverse("budget_list"), {"month": value})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["month"], current)

    def test_valid_month_is_kept_with_neighbours(self):
        response = self.client.get(reverse("budget_list"), {"month": "2026-01"})
        self.assertEqual(response.context["month"], datetime.date(2026, 1, 1))
        self.assertEqual(response.context["prev_month"], "2025-12")
        self.assertEqual(response.context["next_month"], "2026-02")