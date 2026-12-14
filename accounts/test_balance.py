from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import Account
from transactions.models import Category, Transaction

User = get_user_model()


class AccountBalanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("alice", "alice@example.com", "pass12345")
        cls.income, _ = Category.objects.get_or_create(
            user=cls.user, name="Salary", type=Category.Type.INCOME
        )
        cls.expense, _ = Category.objects.get_or_create(
            user=cls.user, name="Food", type=Category.Type.EXPENSE
        )

    def make_account(self, name, initial="100.00", currency="TND"):
        return Account.objects.create(
            user=self.user, name=name, type=Account.Type.BANK,
            currency=currency, initial_balance=Decimal(initial),
        )

    def test_balance_adds_income_and_subtracts_expense(self):
        account = self.make_account("Main")
        Transaction.objects.create(
            account=account, category=self.income, amount=Decimal("50.00")
        )
        Transaction.objects.create(
            account=account, category=self.expense, amount=Decimal("30.00")
        )
        self.assertEqual(account.balance, Decimal("120.00"))

    def test_balance_ignores_other_accounts(self):
        main = self.make_account("Main")
        other = self.make_account("Other", currency="EUR")
        Transaction.objects.create(
            account=other, category=self.income, amount=Decimal("999.00")
        )
        self.assertEqual(main.balance, Decimal("100.00"))
        self.assertEqual(other.balance, Decimal("1099.00"))