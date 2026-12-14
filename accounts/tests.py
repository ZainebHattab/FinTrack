from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Account
from transactions.models import Category, Transaction

User = get_user_model()

PLACEHOLDER_TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "OPTIONS": {
            "loaders": [
                (
                    "django.template.loaders.locmem.Loader",
                    {
                        "accounts/account_list.html": (
                            "{% for a in accounts %}"
                            "{{ a.name }}|{{ a.get_type_display }}|"
                            "{{ a.currency }}|{{ a.balance }}\n"
                            "{% endfor %}"
                        ),
                        "accounts/account_form.html": "{{ form.as_p }}",
                        "accounts/account_confirm_delete.html": (
                            "Delete {{ account.name }}?"
                        ),
                    },
                )
            ],
        },
    }
]


def make_account(user, name="Main", **kwargs):
    kwargs.setdefault("type", Account.Type.BANK)
    return Account.objects.create(user=user, name=name, **kwargs)


class AccountModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )

    def test_defaults_and_str(self):
        account = make_account(self.user, name="Wallet")
        self.assertEqual(account.currency, "TND")
        self.assertEqual(account.initial_balance, Decimal("0.00"))
        self.assertEqual(str(account), "Wallet (TND)")

    def test_balance_equals_initial_balance_for_now(self):
        account = make_account(self.user, initial_balance=Decimal("150.50"))
        self.assertEqual(account.balance, Decimal("150.50"))

    def test_balance_has_two_decimals(self):
        account = make_account(self.user, initial_balance=Decimal("10"))
        self.assertEqual(str(account.balance), "10.00")

    def test_balance_can_be_negative(self):
        account = make_account(self.user, initial_balance=Decimal("-20.00"))
        self.assertEqual(account.balance, Decimal("-20.00"))

    def test_balance_is_computed_not_stored(self):
        field_names = [f.name for f in Account._meta.get_fields()]
        self.assertNotIn("balance", field_names)

    def test_related_name_and_ordering(self):
        make_account(self.user, name="Zeta")
        make_account(self.user, name="Alpha")
        self.assertEqual(
            [a.name for a in self.user.accounts.all()], ["Alpha", "Zeta"]
        )

    def test_deleting_user_deletes_accounts(self):
        make_account(self.user)
        self.user.delete()
        self.assertEqual(Account.objects.count(), 0)


@override_settings(TEMPLATES=PLACEHOLDER_TEMPLATES)
class AccountViewTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            "alice", email="alice@example.com", password="pass12345"
        )
        cls.bob = User.objects.create_user(
            "bob", email="bob@example.com", password="pass12345"
        )

    def setUp(self):
        self.client.force_login(self.alice)

    def messages_of(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]


class LoginRequiredTests(AccountViewTestBase):
    def test_every_page_requires_login(self):
        account = make_account(self.alice)
        urls = [
            reverse("account_list"),
            reverse("account_create"),
            reverse("account_update", args=[account.pk]),
            reverse("account_delete", args=[account.pk]),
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
        self.assertTrue(Account.objects.filter(pk=account.pk).exists())


class AccountListTests(AccountViewTestBase):
    def test_lists_only_own_accounts_ordered_by_name(self):
        make_account(self.alice, name="Zeta")
        make_account(self.alice, name="Alpha")
        make_account(self.bob, name="Bobs")
        response = self.client.get(reverse("account_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [a.name for a in response.context["accounts"]], ["Alpha", "Zeta"]
        )
        self.assertNotContains(response, "Bobs")

    def test_shows_type_currency_and_balance(self):
        make_account(
            self.alice,
            name="Savings box",
            type=Account.Type.SAVINGS,
            currency="EUR",
            initial_balance=Decimal("12.5"),
        )
        response = self.client.get(reverse("account_list"))
        self.assertContains(response, "Savings box|Savings|EUR|12.50")


class AccountCreateTests(AccountViewTestBase):
    url = "/accounts/new/"

    def valid_data(self, **overrides):
        data = {
            "name": "Wallet",
            "type": "cash",
            "currency": "TND",
            "initial_balance": "25.00",
        }
        data.update(overrides)
        return data

    def test_get_context(self):
        response = self.client.get(reverse("account_create"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("form", response.context)
        self.assertIsNone(response.context["account"])

    def test_post_creates_account_for_current_user(self):
        response = self.client.post(reverse("account_create"), self.valid_data())
        self.assertRedirects(
            response, reverse("account_list"), fetch_redirect_response=False
        )
        account = Account.objects.get()
        self.assertEqual(account.user, self.alice)
        self.assertEqual(account.initial_balance, Decimal("25.00"))
        self.assertEqual(self.messages_of(response), ["Account created."])

    def test_user_cannot_be_set_from_post(self):
        self.client.post(
            reverse("account_create"), self.valid_data(user=self.bob.pk)
        )
        self.assertEqual(Account.objects.get().user, self.alice)

    def test_negative_initial_balance_allowed(self):
        self.client.post(
            reverse("account_create"), self.valid_data(initial_balance="-40.00")
        )
        self.assertEqual(Account.objects.get().balance, Decimal("-40.00"))

    def test_initial_balance_defaults_to_zero_when_blank_is_not_allowed(self):
        response = self.client.post(
            reverse("account_create"), self.valid_data(initial_balance="")
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("initial_balance", response.context["form"].errors)

    def test_invalid_data_shows_errors_and_creates_nothing(self):
        cases = {
            "name": {"name": ""},
            "type": {"type": "crypto"},
            "currency": {"currency": "GBP"},
            "initial_balance": {"initial_balance": "abc"},
        }
        for field, override in cases.items():
            with self.subTest(field=field):
                response = self.client.post(
                    reverse("account_create"), self.valid_data(**override)
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Account.objects.count(), 0)


class AccountUpdateTests(AccountViewTestBase):
    def setUp(self):
        super().setUp()
        self.account = make_account(
            self.alice, name="Old", initial_balance=Decimal("10.00")
        )
        self.url = reverse("account_update", args=[self.account.pk])

    def test_get_context(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["account"], self.account)
        self.assertIn("form", response.context)

    def test_post_updates_account(self):
        response = self.client.post(
            self.url,
            {
                "name": "New",
                "type": "card",
                "currency": "USD",
                "initial_balance": "99.99",
            },
        )
        self.assertRedirects(
            response, reverse("account_list"), fetch_redirect_response=False
        )
        self.account.refresh_from_db()
        self.assertEqual(self.account.name, "New")
        self.assertEqual(self.account.type, "card")
        self.assertEqual(self.account.currency, "USD")
        self.assertEqual(self.account.balance, Decimal("99.99"))
        self.assertEqual(self.messages_of(response), ["Account updated."])

    def test_invalid_post_shows_errors_and_keeps_data(self):
        response = self.client.post(
            self.url,
            {"name": "", "type": "cash", "currency": "TND", "initial_balance": "1"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.account.refresh_from_db()
        self.assertEqual(self.account.name, "Old")

    def test_other_users_account_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        response = self.client.post(
            self.url,
            {"name": "Hacked", "type": "cash", "currency": "TND", "initial_balance": "0"},
        )
        self.assertEqual(response.status_code, 404)
        self.account.refresh_from_db()
        self.assertEqual(self.account.name, "Old")

    def test_missing_account_is_404(self):
        response = self.client.get(reverse("account_update", args=[999999]))
        self.assertEqual(response.status_code, 404)


class AccountDeleteTests(AccountViewTestBase):
    def setUp(self):
        super().setUp()
        self.account = make_account(self.alice, name="Doomed")
        self.url = reverse("account_delete", args=[self.account.pk])

    def test_get_shows_confirmation_and_deletes_nothing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["account"], self.account)
        self.assertTrue(Account.objects.filter(pk=self.account.pk).exists())

    def test_post_deletes_account(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("account_list"), fetch_redirect_response=False
        )
        self.assertFalse(Account.objects.filter(pk=self.account.pk).exists())
        self.assertEqual(self.messages_of(response), ["Account deleted."])

    def test_other_users_account_is_404(self):
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(Account.objects.filter(pk=self.account.pk).exists())

class AccountCurrencyLockTests(AccountViewTestBase):
    def setUp(self):
        super().setUp()
        self.account = make_account(self.alice, name="Main", currency="TND")
        self.url = reverse("account_update", args=[self.account.pk])

    def add_transaction(self):
        category, _ = Category.objects.get_or_create(
            user=self.alice, name="Food", type=Category.Type.EXPENSE
        )
        Transaction.objects.create(
            account=self.account, category=category, amount=Decimal("5.00")
        )

    def post_currency(self, currency):
        return self.client.post(
            self.url,
            {"name": "Main", "type": "bank", "currency": currency, "initial_balance": "0"},
        )

    def test_currency_is_locked_once_account_has_transactions(self):
        self.add_transaction()
        response = self.post_currency("EUR")
        self.assertRedirects(
            response, reverse("account_list"), fetch_redirect_response=False
        )
        self.account.refresh_from_db()
        self.assertEqual(self.account.currency, "TND")

    def test_currency_field_is_disabled_when_account_has_transactions(self):
        self.add_transaction()
        response = self.client.get(self.url)
        self.assertTrue(response.context["form"].fields["currency"].disabled)

    def test_currency_editable_without_transactions(self):
        self.post_currency("EUR")
        self.account.refresh_from_db()
        self.assertEqual(self.account.currency, "EUR")