import csv
import io
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.messages import ERROR, get_messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.db.models import RestrictedError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .defaults import DEFAULT_CATEGORIES
from .forms import CategoryForm, TransactionForm
from .models import Category, Transaction
from budgets.models import Alert, Budget
from .csvutils import safe_cell

User = get_user_model()

PLACEHOLDER_TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [
                (
                    "django.template.loaders.locmem.Loader",
                    {
                        "transactions/category_list.html": (
                            "{% for c in categories %}"
                            "{{ c.name }}|{{ c.get_type_display }}\n"
                            "{% endfor %}"
                        ),
                        "transactions/category_form.html": "{{ form.as_p }}",
                        "transactions/category_confirm_delete.html": (
                            "Delete {{ category.name }}?"
                        ),
                        "transactions/transaction_list.html": (
                            "{% for t in transactions %}"
                            "{{ t.account.name }}|{{ t.category.name }}|"
                            "{{ t.amount }}|{{ t.currency }}|{{ t.type }}|"
                            "{{ t.description }}\n"
                            "{% endfor %}"
                            "{% for t in totals %}"
                            "TOTAL {{ t.currency }} {{ t.income }} "
                            "{{ t.expense }} {{ t.net }}\n"
                            "{% endfor %}"
                        ),
                        "transactions/transaction_form.html": "{{ form.as_p }}",
                        "transactions/transaction_confirm_delete.html": (
                            "Delete {{ transaction.description }}?"
                        ),
                        "transactions/transaction_import.html": (
                            "{{ form.non_field_errors }}{{ form.file.errors }}"
                            "{% for e in row_errors %}"
                            "Row {{ e.row }}: {{ e.message }}\n"
                            "{% endfor %}"
                        ),
                    },
                )
            ],
        },
    }
]


def cat(user, name, type_=Category.Type.EXPENSE):
    """One of the user's default categories."""
    return user.categories.get(name=name, type=type_)


def make_account(user, name="Main", **kwargs):
    kwargs.setdefault("type", Account.Type.BANK)
    return Account.objects.create(user=user, name=name, **kwargs)


def make_tx(account, category, amount="10.00", **kwargs):
    return Transaction.objects.create(
        account=account, category=category, amount=Decimal(amount), **kwargs
    )


# ---------------------------------------------------------------- models


class CategoryModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )
        cls.bob = User.objects.create_user(
            "bob", email="bob@example.com", password="pass12345"
        )

    def test_default_categories_created_at_signup(self):
        self.assertEqual(
            self.alice.categories.filter(type="income").count(),
            len(DEFAULT_CATEGORIES["income"]),
        )
        self.assertEqual(
            self.alice.categories.filter(type="expense").count(),
            len(DEFAULT_CATEGORIES["expense"]),
        )
        self.assertEqual(
            set(
                self.alice.categories.filter(type="expense").values_list(
                    "name", flat=True
                )
            ),
            set(DEFAULT_CATEGORIES["expense"]),
        )

    def test_categories_are_per_user(self):
        total = sum(len(v) for v in DEFAULT_CATEGORIES.values())
        self.assertEqual(self.alice.categories.count(), total)
        self.assertEqual(self.bob.categories.count(), total)
        self.assertEqual(Category.objects.count(), 2 * total)

    def test_str(self):
        self.assertEqual(str(cat(self.alice, "Food")), "Food (Expense)")

    def test_ordering_by_type_then_name(self):
        rows = list(self.alice.categories.values_list("type", "name"))
        self.assertEqual(rows, sorted(rows))

    def test_unique_per_user_and_type(self):
        with self.assertRaises(IntegrityError):
            with db_transaction.atomic():
                Category.objects.create(
                    user=self.alice, name="Food", type=Category.Type.EXPENSE
                )

    def test_same_name_allowed_for_other_type(self):
        # "Other" already exists as income and expense
        self.assertEqual(self.alice.categories.filter(name="Other").count(), 2)

    def test_deleting_user_deletes_categories(self):
        self.alice.delete()
        self.assertFalse(Category.objects.filter(user_id=self.alice.pk).exists())


class TransactionModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )
        cls.bob = User.objects.create_user(
            "bob", email="bob@example.com", password="pass12345"
        )
        cls.account = make_account(cls.alice, currency="EUR")
        cls.food = cat(cls.alice, "Food")
        cls.allowance = cat(cls.alice, "Allowance", Category.Type.INCOME)

    def test_type_and_currency_are_derived(self):
        expense = make_tx(self.account, self.food)
        income = make_tx(self.account, self.allowance)
        self.assertEqual(expense.type, "expense")
        self.assertEqual(expense.get_type_display(), "Expense")
        self.assertEqual(income.type, "income")
        self.assertEqual(expense.currency, "EUR")

    def test_no_stored_type_or_currency_field(self):
        names = [f.name for f in Transaction._meta.get_fields()]
        self.assertNotIn("type", names)
        self.assertNotIn("currency", names)

    def test_amount_must_be_positive(self):
        for bad in ("0", "0.00", "-5"):
            with self.subTest(amount=bad):
                tx = Transaction(
                    account=self.account, category=self.food, amount=Decimal(bad)
                )
                with self.assertRaises(ValidationError):
                    tx.full_clean()

    def test_smallest_amount_is_valid(self):
        Transaction(
            account=self.account, category=self.food, amount=Decimal("0.01")
        ).full_clean()

    def test_category_of_another_user_is_rejected(self):
        tx = Transaction(
            account=self.account,
            category=cat(self.bob, "Food"),
            amount=Decimal("5"),
        )
        with self.assertRaises(ValidationError):
            tx.full_clean()

    def test_date_defaults_to_today_and_description_is_optional(self):
        tx = make_tx(self.account, self.food)
        self.assertEqual(tx.date, timezone.localdate())
        self.assertEqual(tx.description, "")
        self.assertIsNotNone(tx.created_at)

    def test_ordering_newest_first(self):
        old = make_tx(self.account, self.food, date=date(2026, 1, 1))
        new = make_tx(self.account, self.food, date=date(2026, 3, 1))
        mid = make_tx(self.account, self.food, date=date(2026, 2, 1))
        self.assertEqual(list(Transaction.objects.all()), [new, mid, old])

    def test_category_with_transactions_cannot_be_deleted(self):
        make_tx(self.account, self.food)
        with self.assertRaises(RestrictedError):
            self.food.delete()
        self.assertTrue(Category.objects.filter(pk=self.food.pk).exists())

    def test_unused_category_can_be_deleted(self):
        self.food.delete()
        self.assertFalse(Category.objects.filter(pk=self.food.pk).exists())

    def test_deleting_account_deletes_its_transactions(self):
        other = make_account(self.alice, name="Other")
        make_tx(self.account, self.food)
        kept = make_tx(other, self.food)
        self.account.delete()
        self.assertEqual(list(Transaction.objects.all()), [kept])
        self.assertTrue(Category.objects.filter(pk=self.food.pk).exists())

    def test_deleting_user_with_transactions_works(self):
        make_tx(self.account, self.food)
        make_tx(self.account, self.allowance)
        self.alice.delete()
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(Account.objects.filter(user_id=self.alice.pk).count(), 0)
        self.assertEqual(Category.objects.filter(user_id=self.alice.pk).count(), 0)


# --------------------------------------------------------------- balance


class BalanceWiringTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )
        cls.food = cat(cls.user, "Food")
        cls.allowance = cat(cls.user, "Allowance", Category.Type.INCOME)

    def test_no_transactions_balance_is_initial(self):
        account = make_account(self.user, initial_balance=Decimal("40"))
        self.assertEqual(account.transactions_total(), Decimal("0.00"))
        self.assertEqual(account.balance, Decimal("40.00"))

    def test_income_adds_and_expense_subtracts(self):
        account = make_account(self.user, initial_balance=Decimal("100.00"))
        make_tx(account, self.allowance, "50")
        make_tx(account, self.food, "20.50")
        self.assertEqual(account.transactions_total(), Decimal("29.50"))
        self.assertEqual(account.balance, Decimal("129.50"))
        self.assertEqual(str(account.balance), "129.50")

    def test_balance_can_go_negative(self):
        account = make_account(self.user)
        make_tx(account, self.food, "30")
        self.assertEqual(account.balance, Decimal("-30.00"))

    def test_each_account_has_its_own_balance_and_currency(self):
        tnd = make_account(self.user, "TND acc", initial_balance=Decimal("100"))
        eur = make_account(
            self.user, "EUR acc", currency="EUR", initial_balance=Decimal("200")
        )
        make_tx(tnd, self.allowance, "10")
        make_tx(eur, self.food, "5")
        self.assertEqual(tnd.balance, Decimal("110.00"))
        self.assertEqual(eur.balance, Decimal("195.00"))

    def test_balance_follows_edits_and_deletes(self):
        account = make_account(self.user, initial_balance=Decimal("100"))
        tx = make_tx(account, self.food, "20")
        self.assertEqual(account.balance, Decimal("80.00"))
        tx.category = self.allowance  # expense -> income flips the sign
        tx.save()
        self.assertEqual(account.balance, Decimal("120.00"))
        tx.delete()
        self.assertEqual(account.balance, Decimal("100.00"))


# ----------------------------------------------------------------- forms


class FormSignatureTests(TestCase):
    def test_user_is_required(self):
        with self.assertRaises(TypeError):
            CategoryForm()
        with self.assertRaises(TypeError):
            TransactionForm()


# ----------------------------------------------------------------- views


@override_settings(TEMPLATES=PLACEHOLDER_TEMPLATES)
class ViewTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )
        cls.bob = User.objects.create_user(
            "bob", email="bob@example.com", password="pass12345"
        )
        cls.account = make_account(
            cls.alice, "Main", initial_balance=Decimal("100.00")
        )
        cls.food = cat(cls.alice, "Food")
        cls.allowance = cat(cls.alice, "Allowance", Category.Type.INCOME)
        cls.bob_account = make_account(cls.bob, "Bob account")
        cls.bob_food = cat(cls.bob, "Food")

    def setUp(self):
        self.client.force_login(self.alice)

    def messages_of(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]


class LoginRequiredTests(ViewTestBase):
    def test_every_page_requires_login(self):
        tx = make_tx(self.account, self.food)
        urls = [
            reverse("category_list"),
            reverse("category_create"),
            reverse("category_update", args=[self.food.pk]),
            reverse("category_delete", args=[self.food.pk]),
            reverse("transaction_list"),
            reverse("transaction_create"),
            reverse("transaction_update", args=[tx.pk]),
            reverse("transaction_delete", args=[tx.pk]),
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
        self.assertTrue(Transaction.objects.filter(pk=tx.pk).exists())
        self.assertTrue(Category.objects.filter(pk=self.food.pk).exists())


class CategoryListTests(ViewTestBase):
    def test_lists_only_own_categories_ordered_by_type_then_name(self):
        Category.objects.create(user=self.alice, name="Zzz", type="expense")
        Category.objects.create(user=self.bob, name="Bobs", type="expense")
        response = self.client.get(reverse("category_list"))
        self.assertEqual(response.status_code, 200)
        rows = [(c.type, c.name) for c in response.context["categories"]]
        self.assertEqual(rows, sorted(rows))
        self.assertIn(("expense", "Zzz"), rows)
        self.assertEqual(len(rows), self.alice.categories.count())
        self.assertNotContains(response, "Bobs")

    def test_shows_type_label(self):
        response = self.client.get(reverse("category_list"))
        self.assertContains(response, "Food|Expense")
        self.assertContains(response, "Allowance|Income")


class CategoryCreateTests(ViewTestBase):
    def test_get_context(self):
        response = self.client.get(reverse("category_create"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("form", response.context)
        self.assertIsNone(response.context["category"])

    def test_post_creates_category_for_current_user(self):
        response = self.client.post(
            reverse("category_create"), {"name": "Pets", "type": "expense"}
        )
        self.assertRedirects(
            response, reverse("category_list"), fetch_redirect_response=False
        )
        category = Category.objects.get(name="Pets")
        self.assertEqual(category.user, self.alice)
        self.assertEqual(category.type, "expense")
        self.assertEqual(self.messages_of(response), ["Category created."])

    def test_user_cannot_be_set_from_post(self):
        self.client.post(
            reverse("category_create"),
            {"name": "Pets", "type": "expense", "user": self.bob.pk},
        )
        self.assertEqual(Category.objects.get(name="Pets").user, self.alice)

    def test_duplicate_name_and_type_rejected_case_insensitive(self):
        before = Category.objects.count()
        response = self.client.post(
            reverse("category_create"), {"name": "food", "type": "expense"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.assertEqual(Category.objects.count(), before)

    def test_same_name_other_type_allowed(self):
        response = self.client.post(
            reverse("category_create"), {"name": "Food", "type": "income"}
        )
        self.assertRedirects(
            response, reverse("category_list"), fetch_redirect_response=False
        )
        self.assertTrue(
            Category.objects.filter(user=self.alice, name="Food", type="income")
        )

    def test_other_users_name_does_not_conflict(self):
        Category.objects.create(user=self.bob, name="Pets", type="expense")
        response = self.client.post(
            reverse("category_create"), {"name": "Pets", "type": "expense"}
        )
        self.assertEqual(response.status_code, 302)

    def test_invalid_data_shows_errors_and_creates_nothing(self):
        before = Category.objects.count()
        cases = {
            "name": {"name": "", "type": "expense"},
            "type": {"name": "Pets", "type": "crypto"},
        }
        for field, data in cases.items():
            with self.subTest(field=field):
                response = self.client.post(reverse("category_create"), data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Category.objects.count(), before)


class CategoryUpdateTests(ViewTestBase):
    def setUp(self):
        super().setUp()
        self.category = Category.objects.create(
            user=self.alice, name="Old", type="expense"
        )
        self.url = reverse("category_update", args=[self.category.pk])

    def test_get_context_has_no_type_field(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["category"], self.category)
        self.assertNotIn("type", response.context["form"].fields)

    def test_post_renames_category(self):
        response = self.client.post(self.url, {"name": "New"})
        self.assertRedirects(
            response, reverse("category_list"), fetch_redirect_response=False
        )
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "New")
        self.assertEqual(self.messages_of(response), ["Category updated."])

    def test_type_cannot_be_changed(self):
        self.client.post(self.url, {"name": "New", "type": "income"})
        self.category.refresh_from_db()
        self.assertEqual(self.category.type, "expense")

    def test_saving_same_name_is_allowed(self):
        response = self.client.post(self.url, {"name": "Old"})
        self.assertEqual(response.status_code, 302)

    def test_rename_to_existing_name_rejected(self):
        response = self.client.post(self.url, {"name": "Food"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Old")

    def test_other_users_category_is_404(self):
        url = reverse("category_update", args=[self.bob_food.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"name": "Hacked"}).status_code, 404)
        self.bob_food.refresh_from_db()
        self.assertEqual(self.bob_food.name, "Food")

    def test_missing_category_is_404(self):
        response = self.client.get(reverse("category_update", args=[999999]))
        self.assertEqual(response.status_code, 404)


class CategoryDeleteTests(ViewTestBase):
    def setUp(self):
        super().setUp()
        self.category = Category.objects.create(
            user=self.alice, name="Doomed", type="expense"
        )
        self.url = reverse("category_delete", args=[self.category.pk])

    def test_get_shows_confirmation_and_deletes_nothing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["category"], self.category)
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

    def test_post_deletes_unused_category(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("category_list"), fetch_redirect_response=False
        )
        self.assertFalse(Category.objects.filter(pk=self.category.pk).exists())
        self.assertEqual(self.messages_of(response), ["Category deleted."])

    def test_category_with_transactions_is_refused(self):
        make_tx(self.account, self.category)
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("category_list"), fetch_redirect_response=False
        )
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())
        self.assertEqual(
            self.messages_of(response),
            ["This category has transactions and cannot be deleted."],
        )
        self.assertEqual(
            [m.level for m in get_messages(response.wsgi_request)], [ERROR]
        )

    def test_other_users_category_is_404(self):
        url = reverse("category_delete", args=[self.bob_food.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertTrue(Category.objects.filter(pk=self.bob_food.pk).exists())


class TransactionListTests(ViewTestBase):
    def setUp(self):
        super().setUp()
        self.eur = make_account(self.alice, "Euro", currency="EUR")
        self.t1 = make_tx(
            self.account, self.food, "10.00", date=date(2026, 1, 10), description="t1"
        )
        self.t2 = make_tx(
            self.account,
            self.allowance,
            "100.00",
            date=date(2026, 2, 10),
            description="t2",
        )
        self.t3 = make_tx(
            self.eur, self.food, "5.00", date=date(2026, 3, 10), description="t3"
        )
        make_tx(self.bob_account, self.bob_food, "999.00", description="bobs")
        self.url = reverse("transaction_list")

    def rows(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return [t.description for t in response.context["transactions"]]

    def test_lists_only_own_transactions_newest_first(self):
        response = self.client.get(self.url)
        self.assertEqual(
            [t.description for t in response.context["transactions"]],
            ["t3", "t2", "t1"],
        )
        self.assertNotContains(response, "bobs")

    def test_row_values(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Euro|Food|5.00|EUR|expense|t3")
        self.assertContains(response, "Main|Allowance|100.00|TND|income|t2")

    def test_filter_by_account(self):
        self.assertEqual(self.rows(account=self.account.pk), ["t2", "t1"])

    def test_filter_by_category(self):
        self.assertEqual(self.rows(category=self.food.pk), ["t3", "t1"])

    def test_filter_by_type(self):
        self.assertEqual(self.rows(type="income"), ["t2"])
        self.assertEqual(self.rows(type="expense"), ["t3", "t1"])

    def test_filter_by_dates(self):
        self.assertEqual(self.rows(date_from="2026-02-01"), ["t3", "t2"])
        self.assertEqual(self.rows(date_to="2026-02-28"), ["t2", "t1"])
        self.assertEqual(
            self.rows(date_from="2026-02-10", date_to="2026-02-10"), ["t2"]
        )

    def test_filters_combine(self):
        self.assertEqual(self.rows(account=self.eur.pk, type="expense"), ["t3"])
        self.assertEqual(self.rows(account=self.eur.pk, type="income"), [])

    def test_invalid_filters_are_reported_and_not_applied(self):
        cases = {
            "date_from": {"date_from": "not-a-date"},
            "account": {"account": "abc"},
            "type": {"type": "gift"},
        }
        for field, params in cases.items():
            with self.subTest(field=field):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["filter_form"].errors)
                self.assertEqual(len(response.context["transactions"]), 3)

    def test_other_users_account_or_category_in_filter_is_invalid(self):
        for params in (
            {"account": self.bob_account.pk},
            {"category": self.bob_food.pk},
        ):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertTrue(response.context["filter_form"].errors)
                self.assertNotContains(response, "bobs")
                self.assertEqual(len(response.context["transactions"]), 3)

    def test_reversed_date_range_is_an_error(self):
        response = self.client.get(
            self.url, {"date_from": "2026-03-01", "date_to": "2026-01-01"}
        )
        self.assertIn("date_to", response.context["filter_form"].errors)

    def test_totals_are_per_currency_and_never_mixed(self):
        response = self.client.get(self.url)
        self.assertEqual(
            response.context["totals"],
            [
                {
                    "currency": "EUR",
                    "income": Decimal("0.00"),
                    "expense": Decimal("5.00"),
                    "net": Decimal("-5.00"),
                },
                {
                    "currency": "TND",
                    "income": Decimal("100.00"),
                    "expense": Decimal("10.00"),
                    "net": Decimal("90.00"),
                },
            ],
        )

    def test_totals_follow_the_filters(self):
        response = self.client.get(self.url, {"account": self.account.pk})
        self.assertEqual(
            [t["currency"] for t in response.context["totals"]], ["TND"]
        )

    def test_totals_empty_when_no_results(self):
        response = self.client.get(self.url, {"date_from": "2030-01-01"})
        self.assertEqual(response.context["totals"], [])
        self.assertEqual(len(response.context["transactions"]), 0)

    def test_pagination_and_totals_cover_all_pages(self):
        for _ in range(22):
            make_tx(self.account, self.food, "1.00", description="extra")
        page1 = self.client.get(self.url)
        self.assertTrue(page1.context["is_paginated"])
        self.assertEqual(len(page1.context["transactions"]), 20)
        page2 = self.client.get(self.url, {"page": 2})
        self.assertEqual(len(page2.context["transactions"]), 5)
        tnd = [t for t in page1.context["totals"] if t["currency"] == "TND"][0]
        self.assertEqual(tnd["expense"], Decimal("32.00"))

    def test_querystring_keeps_filters_without_page(self):
        for _ in range(22):
            make_tx(self.account, self.food, "1.00")
        response = self.client.get(
            self.url, {"account": self.account.pk, "page": 2}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["querystring"], f"account={self.account.pk}"
        )


class TransactionCreateTests(ViewTestBase):
    url = "/transactions/new/"

    def valid_data(self, **overrides):
        data = {
            "account": self.account.pk,
            "category": self.food.pk,
            "amount": "12.50",
            "date": "2026-03-15",
            "description": "Lunch",
        }
        data.update(overrides)
        return data

    def test_get_context(self):
        response = self.client.get(reverse("transaction_create"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("form", response.context)
        self.assertIsNone(response.context["transaction"])
        self.assertEqual(
            response.context["form"]["date"].value(), timezone.localdate()
        )

    def test_form_offers_only_own_accounts_and_categories(self):
        response = self.client.get(reverse("transaction_create"))
        form = response.context["form"]
        self.assertEqual(set(form.fields["account"].queryset), {self.account})
        self.assertEqual(
            set(form.fields["category"].queryset), set(self.alice.categories.all())
        )

    def test_account_query_param_preselects_own_account(self):
        response = self.client.get(
            reverse("transaction_create"), {"account": self.account.pk}
        )
        self.assertEqual(
            response.context["form"].initial.get("account"), str(self.account.pk)
        )

    def test_account_query_param_ignored_if_not_own_or_invalid(self):
        for value in (self.bob_account.pk, "abc"):
            with self.subTest(value=value):
                response = self.client.get(
                    reverse("transaction_create"), {"account": value}
                )
                self.assertNotIn("account", response.context["form"].initial)

    def test_post_creates_transaction_and_balance_follows(self):
        response = self.client.post(reverse("transaction_create"), self.valid_data())
        self.assertRedirects(
            response, reverse("transaction_list"), fetch_redirect_response=False
        )
        tx = Transaction.objects.get()
        self.assertEqual(tx.account, self.account)
        self.assertEqual(tx.category, self.food)
        self.assertEqual(tx.amount, Decimal("12.50"))
        self.assertEqual(tx.date, date(2026, 3, 15))
        self.assertEqual(self.messages_of(response), ["Transaction created."])
        self.assertEqual(self.account.balance, Decimal("87.50"))

    def test_income_increases_balance(self):
        self.client.post(
            reverse("transaction_create"),
            self.valid_data(category=self.allowance.pk, amount="40"),
        )
        self.assertEqual(self.account.balance, Decimal("140.00"))

    def test_description_is_optional(self):
        response = self.client.post(
            reverse("transaction_create"), self.valid_data(description="")
        )
        self.assertEqual(response.status_code, 302)

    def test_account_of_another_user_rejected(self):
        response = self.client.post(
            reverse("transaction_create"),
            self.valid_data(account=self.bob_account.pk),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("account", response.context["form"].errors)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_category_of_another_user_rejected(self):
        response = self.client.post(
            reverse("transaction_create"),
            self.valid_data(category=self.bob_food.pk),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("category", response.context["form"].errors)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_invalid_data_shows_errors_and_creates_nothing(self):
        cases = {
            "amount": [
                {"amount": "0"},
                {"amount": "-1"},
                {"amount": "abc"},
                {"amount": ""},
                {"amount": "1.234"},
            ],
            "date": [{"date": ""}, {"date": "2026-13-45"}],
            "description": [{"description": "x" * 201}],
            "account": [{"account": ""}, {"account": "999999"}],
            "category": [{"category": ""}, {"category": "999999"}],
        }
        for field, overrides in cases.items():
            for override in overrides:
                with self.subTest(field=field, override=override):
                    response = self.client.post(
                        reverse("transaction_create"), self.valid_data(**override)
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Transaction.objects.count(), 0)


class TransactionUpdateTests(ViewTestBase):
    def setUp(self):
        super().setUp()
        self.eur = make_account(self.alice, "Euro", currency="EUR")
        self.tx = make_tx(
            self.account,
            self.food,
            "20.00",
            date=date(2026, 1, 1),
            description="Old",
        )
        self.url = reverse("transaction_update", args=[self.tx.pk])

    def valid_data(self, **overrides):
        data = {
            "account": self.eur.pk,
            "category": self.allowance.pk,
            "amount": "99.99",
            "date": "2026-04-01",
            "description": "Changed",
        }
        data.update(overrides)
        return data

    def test_get_context(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["transaction"], self.tx)
        self.assertIn("form", response.context)

    def test_post_updates_transaction(self):
        response = self.client.post(self.url, self.valid_data())
        self.assertRedirects(
            response, reverse("transaction_list"), fetch_redirect_response=False
        )
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.account, self.eur)
        self.assertEqual(self.tx.category, self.allowance)
        self.assertEqual(self.tx.amount, Decimal("99.99"))
        self.assertEqual(self.tx.date, date(2026, 4, 1))
        self.assertEqual(self.tx.description, "Changed")
        self.assertEqual(self.messages_of(response), ["Transaction updated."])

    def test_balances_follow_the_edit(self):
        self.assertEqual(self.account.balance, Decimal("80.00"))
        self.client.post(self.url, self.valid_data())
        self.assertEqual(self.account.balance, Decimal("100.00"))
        self.assertEqual(self.eur.balance, Decimal("99.99"))

    def test_changing_category_type_flips_the_sign(self):
        self.client.post(
            self.url,
            self.valid_data(
                account=self.account.pk,
                category=self.allowance.pk,
                amount="20.00",
            ),
        )
        self.assertEqual(self.account.balance, Decimal("120.00"))

    def test_invalid_post_shows_errors_and_keeps_data(self):
        response = self.client.post(self.url, self.valid_data(amount="0"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("amount", response.context["form"].errors)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.amount, Decimal("20.00"))

    def test_cannot_move_to_another_users_account_or_category(self):
        for override, field in (
            ({"account": self.bob_account.pk}, "account"),
            ({"category": self.bob_food.pk}, "category"),
        ):
            with self.subTest(field=field):
                response = self.client.post(self.url, self.valid_data(**override))
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.tx.refresh_from_db()
        self.assertEqual(self.tx.account, self.account)
        self.assertEqual(self.tx.category, self.food)

    def test_other_users_transaction_is_404(self):
        other = make_tx(self.bob_account, self.bob_food, "7.00", description="bobs")
        url = reverse("transaction_update", args=[other.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(
            self.client.post(url, self.valid_data(description="Hacked")).status_code,
            404,
        )
        other.refresh_from_db()
        self.assertEqual(other.description, "bobs")

    def test_missing_transaction_is_404(self):
        response = self.client.get(reverse("transaction_update", args=[999999]))
        self.assertEqual(response.status_code, 404)


class TransactionDeleteTests(ViewTestBase):
    def setUp(self):
        super().setUp()
        self.tx = make_tx(self.account, self.food, "20.00", description="Doomed")
        self.url = reverse("transaction_delete", args=[self.tx.pk])

    def test_get_shows_confirmation_and_deletes_nothing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["transaction"], self.tx)
        self.assertTrue(Transaction.objects.filter(pk=self.tx.pk).exists())

    def test_post_deletes_transaction_and_balance_follows(self):
        self.assertEqual(self.account.balance, Decimal("80.00"))
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("transaction_list"), fetch_redirect_response=False
        )
        self.assertFalse(Transaction.objects.filter(pk=self.tx.pk).exists())
        self.assertEqual(self.messages_of(response), ["Transaction deleted."])
        self.assertEqual(self.account.balance, Decimal("100.00"))

    def test_other_users_transaction_is_404(self):
        other = make_tx(self.bob_account, self.bob_food)
        url = reverse("transaction_delete", args=[other.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertTrue(Transaction.objects.filter(pk=other.pk).exists())


class AccountDeletionCascadeTests(ViewTestBase):
    def test_deleting_account_through_the_view_deletes_its_transactions(self):
        make_tx(self.account, self.food)
        make_tx(self.account, self.allowance)
        response = self.client.post(
            reverse("account_delete", args=[self.account.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertTrue(Category.objects.filter(pk=self.food.pk).exists())

# ------------------------------------------------------------ CSV export


def csv_rows(response):
    text = response.content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text, newline="")))


class SafeCellTests(TestCase):
    def test_dangerous_prefixes_are_neutralised(self):
        for value in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"):
            with self.subTest(value=value):
                self.assertEqual(safe_cell(value), "'" + value)

    def test_normal_text_is_unchanged(self):
        for value in ("Lunch", "a=b", "Café", "12.50", ""):
            with self.subTest(value=value):
                self.assertEqual(safe_cell(value), value)


class TransactionExportTests(ViewTestBase):
    def setUp(self):
        super().setUp()
        self.eur = make_account(self.alice, "Euro", currency="EUR")
        make_tx(self.account, self.food, "10.00", date=date(2026, 1, 10), description="t1")
        make_tx(self.account, self.allowance, "100.00", date=date(2026, 2, 10), description="t2")
        make_tx(self.eur, self.food, "5.00", date=date(2026, 3, 10), description="t3")
        make_tx(self.bob_account, self.bob_food, "999.00", description="bobs")

    def export(self, **params):
        response = self.client.get(reverse("transaction_export"), params)
        self.assertEqual(response.status_code, 200)
        return csv_rows(response)

    def descriptions(self, **params):
        return [row[6] for row in self.export(**params)[1:]]

    def test_requires_login(self):
        self.client.logout()
        url = reverse("transaction_export")
        response = self.client.get(url)
        self.assertRedirects(
            response, f"{reverse('login')}?next={url}", fetch_redirect_response=False
        )

    def test_post_not_allowed(self):
        response = self.client.post(reverse("transaction_export"))
        self.assertEqual(response.status_code, 405)

    def test_download_headers_and_bom(self):
        response = self.client.get(reverse("transaction_export"))
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        filename = f"fintrack-transactions-{timezone.localdate():%Y-%m-%d}.csv"
        self.assertEqual(
            response["Content-Disposition"], f'attachment; filename="{filename}"'
        )
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))

    def test_header_and_row_values(self):
        rows = self.export()
        self.assertEqual(
            rows[0],
            ["date", "account", "category", "type", "amount", "currency", "description"],
        )
        self.assertEqual(
            rows[1], ["2026-03-10", "Euro", "Food", "expense", "5.00", "EUR", "t3"]
        )
        self.assertEqual(
            rows[2],
            ["2026-02-10", "Main", "Allowance", "income", "100.00", "TND", "t2"],
        )

    def test_only_own_rows_newest_first(self):
        self.assertEqual(self.descriptions(), ["t3", "t2", "t1"])

    def test_amounts_have_two_decimals(self):
        make_tx(self.account, self.food, "7", description="seven")
        rows = {row[6]: row[4] for row in self.export()[1:]}
        self.assertEqual(rows["seven"], "7.00")

    def test_filters_like_the_list(self):
        self.assertEqual(self.descriptions(account=self.account.pk), ["t2", "t1"])
        self.assertEqual(self.descriptions(category=self.food.pk), ["t3", "t1"])
        self.assertEqual(self.descriptions(type="income"), ["t2"])
        self.assertEqual(self.descriptions(date_from="2026-02-01"), ["t3", "t2"])
        self.assertEqual(self.descriptions(date_to="2026-02-28"), ["t2", "t1"])
        self.assertEqual(
            self.descriptions(account=self.eur.pk, type="expense"), ["t3"]
        )

    def test_invalid_filters_are_ignored(self):
        for params in (
            {"date_from": "garbage"},
            {"type": "gift"},
            {"account": "abc"},
            {"account": self.bob_account.pk},
            {"category": self.bob_food.pk},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.descriptions(**params), ["t3", "t2", "t1"])

    def test_empty_result_is_only_the_header(self):
        self.assertEqual(len(self.export(date_from="2030-01-01")), 1)

    def test_exports_all_rows_not_one_page_and_ignores_page_param(self):
        for _ in range(22):
            make_tx(self.account, self.food, "1.00", description="extra")
        self.assertEqual(len(self.export()) - 1, 25)
        self.assertEqual(len(self.export(page=2)) - 1, 25)

    def test_formula_injection_is_neutralised(self):
        evil_account = make_account(self.alice, "=cmd")
        evil_category = Category.objects.create(
            user=self.alice, name="@evil", type="expense"
        )
        make_tx(evil_account, evil_category, "1.00", description="+1 beer")
        make_tx(evil_account, self.food, "1.00", description="-3 refund")
        make_tx(evil_account, self.food, "1.00", description="\tsneaky")
        make_tx(evil_account, self.food, "1.00", description="Lunch = fine")
        rows = self.export(account=evil_account.pk)[1:]
        by_description = {row[6]: row for row in rows}
        self.assertEqual(by_description["'+1 beer"][1], "'=cmd")
        self.assertEqual(by_description["'+1 beer"][2], "'@evil")
        self.assertIn("'-3 refund", by_description)
        self.assertIn("'\tsneaky", by_description)
        self.assertIn("Lunch = fine", by_description)  # not at the start: untouched

    def test_accents_survive(self):
        make_tx(self.account, self.food, "1.00", description="Café déjà vu")
        self.assertIn("Café déjà vu", self.descriptions())


# ------------------------------------------------------------ CSV import


class ImportTestBase(ViewTestBase):
    HEADER = "date,amount,description\n"

    def upload(self, content, name="t.csv", **overrides):
        if isinstance(content, str):
            content = content.encode("utf-8")
        data = {
            "account": self.account.pk,
            "category": self.food.pk,
            "file": SimpleUploadedFile(name, content, content_type="text/csv"),
        }
        data.update(overrides)
        return self.client.post(reverse("transaction_import"), data)


class TransactionImportTests(ImportTestBase):
    def test_pages_require_login(self):
        self.client.logout()
        for name in ("transaction_import", "transaction_import_template"):
            url = reverse(name)
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    response = method(url)
                    self.assertRedirects(
                        response,
                        f"{reverse('login')}?next={url}",
                        fetch_redirect_response=False,
                    )
        self.assertEqual(Transaction.objects.count(), 0)

    def test_template_download(self):
        response = self.client.get(reverse("transaction_import_template"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        rows = csv_rows(response)
        self.assertEqual(rows[0], ["date", "amount", "description"])
        self.assertEqual(len(rows), 2)

    def test_get_context(self):
        response = self.client.get(reverse("transaction_import"))
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(response.context["row_errors"], [])
        self.assertEqual(response.context["row_errors_count"], 0)
        self.assertEqual(set(form.fields["account"].queryset), {self.account})
        self.assertEqual(
            set(form.fields["category"].queryset), set(self.alice.categories.all())
        )

    def test_valid_file_creates_transactions_and_balance_follows(self):
        response = self.upload(
            self.HEADER + "2026-03-01,12.50,Lunch\n2026-03-02,3.20,Coffee\n"
        )
        self.assertRedirects(
            response, reverse("transaction_list"), fetch_redirect_response=False
        )
        self.assertEqual(self.messages_of(response), ["2 transactions imported."])
        rows = list(
            Transaction.objects.order_by("date").values_list(
                "account", "category", "date", "amount", "description"
            )
        )
        self.assertEqual(
            rows,
            [
                (self.account.pk, self.food.pk, date(2026, 3, 1), Decimal("12.50"), "Lunch"),
                (self.account.pk, self.food.pk, date(2026, 3, 2), Decimal("3.20"), "Coffee"),
            ],
        )
        self.assertEqual(self.account.balance, Decimal("84.30"))

    def test_single_row_message_is_singular(self):
        response = self.upload(self.HEADER + "2026-03-01,5,One\n")
        self.assertEqual(self.messages_of(response), ["1 transaction imported."])

    def test_income_category_increases_balance(self):
        self.upload(
            self.HEADER + "2026-03-01,40.00,Gift\n", category=self.allowance.pk
        )
        self.assertEqual(self.account.balance, Decimal("140.00"))

    def test_format_tolerance(self):
        content = (
            "\ufeff" + "date,amount,description\r\n"
            " 2026-03-01 , 5.5 , Spaces \r\n"
            "\r\n"
            '2026-03-02,0.01,"Coffee, large"\r\n'
            "2026-03-03,5,\r\n"
        )
        response = self.upload(content)
        self.assertEqual(response.status_code, 302)
        rows = {
            t.date: (t.amount, t.description) for t in Transaction.objects.all()
        }
        self.assertEqual(rows[date(2026, 3, 1)], (Decimal("5.50"), "Spaces"))
        self.assertEqual(rows[date(2026, 3, 2)], (Decimal("0.01"), "Coffee, large"))
        self.assertEqual(rows[date(2026, 3, 3)], (Decimal("5.00"), ""))

    def test_each_kind_of_bad_row_is_reported_with_its_row_number(self):
        cases = [
            ("01/12/2026,5.00,x", "YYYY-MM-DD"),
            ("2026-02-30,5.00,x", "calendar"),
            ("2026-12-01,abc,x", "Amount"),
            ("2026-12-01,0,x", "greater than 0"),
            ("2026-12-01,0.00,x", "greater than 0"),
            ("2026-12-01,-5,x", "Amount"),
            ("2026-12-01,1.234,x", "Amount"),
            ("2026-12-01,.5,x", "Amount"),
            ("2026-12-01,12345678901.00,x", "Amount"),
            ("2026-12-01,12,50,x", "3 columns"),
            ("2026-12-01,5.00", "3 columns"),
            ("2026-12-01,5.00," + "x" * 201, "200 characters"),
        ]
        for row, fragment in cases:
            with self.subTest(row=row):
                response = self.upload(self.HEADER + row + "\n")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["row_errors_count"], 1)
                error = response.context["row_errors"][0]
                self.assertEqual(error["row"], 2)
                self.assertIn(fragment, error["message"])
        self.assertEqual(Transaction.objects.count(), 0)

    def test_all_or_nothing_and_row_numbers(self):
        content = (
            self.HEADER
            + "2026-03-01,10.00,valid\n"
            + "2026-03-02,abc,bad\n"
            + "2026-03-03,10.00,valid\n"
            + "2026-03-04,-1,bad\n"
        )
        response = self.upload(content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([e["row"] for e in response.context["row_errors"]], [3, 5])
        self.assertEqual(response.context["row_errors_count"], 2)
        self.assertIn(
            "2 invalid rows found. Nothing was imported.",
            response.context["form"].non_field_errors(),
        )
        self.assertEqual(Transaction.objects.count(), 0)

    def test_blank_lines_keep_row_numbers_accurate(self):
        response = self.upload(self.HEADER + "\n2026-03-01,abc,x\n")
        self.assertEqual(response.context["row_errors"][0]["row"], 3)

    def test_error_list_is_capped_but_count_is_total(self):
        response = self.upload(self.HEADER + "2026-03-01,abc,x\n" * 60)
        self.assertEqual(len(response.context["row_errors"]), 50)
        self.assertEqual(response.context["row_errors_count"], 60)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_file_level_problems(self):
        too_big = (
            self.HEADER.encode()
            + (b"2026-12-01,1.00," + b"x" * 150 + b"\n") * 8000
        )
        too_many = self.HEADER + "2026-12-01,1.00,x\n" * 1001
        cases = {
            "wrong extension": (b"date,amount,description\n2026-12-01,5,x\n", "t.txt", ".csv"),
            "wrong header": (b"date,amount\n2026-12-01,5\n", "t.csv", "first row"),
            "semicolons": (b"date;amount;description\n2026-12-01;5;x\n", "t.csv", "first row"),
            "header only": (self.HEADER.encode(), "t.csv", "no data rows"),
            "not utf-8": (b"date,amount,description\n2026-12-01,5.00,caf\xe9\n", "t.csv", "UTF-8"),
            "too big": (too_big, "t.csv", "1 MB"),
            "too many rows": (too_many.encode(), "t.csv", "1000"),
        }
        for label, (content, name, fragment) in cases.items():
            with self.subTest(case=label):
                response = self.upload(content, name=name)
                self.assertEqual(response.status_code, 200)
                errors = response.context["form"].errors
                self.assertIn("file", errors)
                self.assertIn(fragment, " ".join(errors["file"]))
        self.assertEqual(Transaction.objects.count(), 0)

    def test_missing_or_empty_file(self):
        response = self.client.post(
            reverse("transaction_import"),
            {"account": self.account.pk, "category": self.food.pk},
        )
        self.assertIn("file", response.context["form"].errors)
        response = self.upload(b"")
        self.assertIn("file", response.context["form"].errors)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_other_users_account_or_category_rejected(self):
        for field, override in (
            ("account", {"account": self.bob_account.pk}),
            ("category", {"category": self.bob_food.pk}),
        ):
            with self.subTest(field=field):
                response = self.upload(self.HEADER + "2026-03-01,5,x\n", **override)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_failure_after_insert_rolls_everything_back(self):
        Budget.objects.create(
            user=self.alice,
            category=self.food,
            month=date(2026, 3, 1),
            currency="TND",
            limit_amount=Decimal("100.00"),
        )
        with patch("transactions.views.sync_alerts", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.upload(self.HEADER + "2026-03-01,5.00,x\n")
        self.assertEqual(Transaction.objects.count(), 0)


class TransactionImportAlertTests(ImportTestBase):
    def setUp(self):
        super().setUp()
        self.budget = Budget.objects.create(
            user=self.alice,
            category=self.food,
            month=date(2026, 3, 1),
            currency="TND",
            limit_amount=Decimal("100.00"),
        )

    def thresholds(self, budget=None):
        return sorted(
            Alert.objects.filter(budget=budget or self.budget).values_list(
                "threshold", flat=True
            )
        )

    def test_alerts_follow_the_import(self):
        self.upload(self.HEADER + "2026-03-05,50.00,half\n")
        self.assertEqual(self.thresholds(), [])
        self.upload(self.HEADER + "2026-03-06,35.00,more\n")
        self.assertEqual(self.thresholds(), [80])
        self.upload(self.HEADER + "2026-03-07,20.00,over\n")
        self.assertEqual(self.thresholds(), [80, 100])

    def test_one_import_can_cross_both_thresholds(self):
        self.upload(self.HEADER + "2026-03-05,60.00,a\n2026-03-06,50.00,b\n")
        self.assertEqual(self.thresholds(), [80, 100])

    def test_each_affected_month_is_synced(self):
        april = Budget.objects.create(
            user=self.alice,
            category=self.food,
            month=date(2026, 4, 1),
            currency="TND",
            limit_amount=Decimal("100.00"),
        )
        self.upload(self.HEADER + "2026-03-05,85.00,m\n2026-04-05,85.00,a\n")
        self.assertEqual(self.thresholds(), [80])
        self.assertEqual(self.thresholds(april), [80])

    def test_other_currency_month_or_category_do_not_count(self):
        transport = Budget.objects.create(
            user=self.alice,
            category=cat(self.alice, "Transport"),
            month=date(2026, 3, 1),
            currency="TND",
            limit_amount=Decimal("100.00"),
        )
        eur = make_account(self.alice, "Euro", currency="EUR")
        self.upload(self.HEADER + "2026-03-05,150.00,eur\n", account=eur.pk)
        self.upload(self.HEADER + "2026-04-05,150.00,april\n")
        self.assertEqual(self.thresholds(), [])
        self.assertEqual(self.thresholds(transport), [])