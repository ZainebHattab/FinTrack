from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from accounts.models import Account
from budgets.models import Alert, Budget, GoalContribution, SavingsGoal
from budgets.signals import sync_on_transaction_delete, sync_on_transaction_save
from transactions.csvutils import CSVFileError, parse_transactions_csv
from transactions.models import Category, Transaction

User = get_user_model()
MONTH = date(2026, 12, 1)


def make_data(user, limit="100.00"):
    account = Account.objects.create(user=user, name="Main", type=Account.Type.BANK)
    category, _ = Category.objects.get_or_create(
        user=user, name="Food", type=Category.Type.EXPENSE
    )
    budget = Budget.objects.create(
        user=user,
        category=category,
        month=MONTH,
        currency="TND",
        limit_amount=Decimal(limit),
    )
    return account, category, budget


class StrTests(TestCase):
    def test_str_of_models(self):
        user = User.objects.create_user("alice", "alice@example.com", "pass12345")
        account, category, budget = make_data(user)
        transaction = Transaction.objects.create(
            account=account, category=category, amount=Decimal("5.00"), date=MONTH
        )
        alert = Alert.objects.create(budget=budget, threshold=80)
        goal = SavingsGoal.objects.create(
            user=user, name="Laptop", target_amount=Decimal("500.00")
        )
        contribution = GoalContribution.objects.create(
            goal=goal, amount=Decimal("10.00"), date=MONTH
        )
        self.assertEqual(str(user), "alice")
        self.assertEqual(str(user.profile), "Profile of alice")
        self.assertEqual(str(transaction), "2026-12-01 Food 5.00 TND")
        self.assertEqual(str(alert), "80% - Food 2026-12 (TND)")
        self.assertEqual(str(contribution), "2026-12-01 10.00 -> Laptop (TND)")


class SignalEdgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("alice", "alice@example.com", "pass12345")

    def test_transaction_date_given_as_string_still_syncs(self):
        account, category, budget = make_data(self.user)
        Transaction.objects.create(
            account=account, category=category, amount=Decimal("85.00"),
            date="2026-12-01",
        )
        self.assertTrue(Alert.objects.filter(budget=budget, threshold=80).exists())

    def test_raw_save_is_ignored(self):
        account, category, budget = make_data(self.user)
        transaction = Transaction.objects.create(
            account=account, category=category, amount=Decimal("85.00"), date=MONTH
        )
        Alert.objects.filter(budget=budget).delete()
        sync_on_transaction_save(sender=Transaction, instance=transaction, raw=True)
        self.assertEqual(Alert.objects.filter(budget=budget).count(), 0)
        sync_on_transaction_save(sender=Transaction, instance=transaction, raw=False)
        self.assertEqual(Alert.objects.filter(budget=budget).count(), 1)

    def test_delete_handler_ignores_missing_account(self):
        _, category, _ = make_data(self.user)
        orphan = Transaction(
            account_id=999999, category=category, amount=Decimal("1.00"), date=MONTH
        )
        sync_on_transaction_delete(sender=Transaction, instance=orphan)  # no error

    def test_deleting_account_removes_its_alerts_and_keeps_budget(self):
        account, category, budget = make_data(self.user)
        Transaction.objects.create(
            account=account, category=category, amount=Decimal("85.00"), date=MONTH
        )
        self.assertEqual(Alert.objects.filter(budget=budget).count(), 1)
        account.delete()
        self.assertEqual(Alert.objects.filter(budget=budget).count(), 0)
        self.assertTrue(Budget.objects.filter(pk=budget.pk).exists())


class UserDeletionTests(TestCase):
    def test_deleting_user_removes_everything_and_spares_others(self):
        alice = User.objects.create_user("alice", "alice@example.com", "pass12345")
        bob = User.objects.create_user("bob", "bob@example.com", "pass12345")
        for user in (alice, bob):
            account, category, budget = make_data(user)
            Transaction.objects.create(
                account=account, category=category, amount=Decimal("90.00"),
                date=MONTH,
            )
            SavingsGoal.objects.create(
                user=user, name="Goal", target_amount=Decimal("100.00")
            )
        alice.delete()
        self.assertFalse(Account.objects.filter(user_id=alice.pk).exists())
        self.assertFalse(Category.objects.filter(user_id=alice.pk).exists())
        self.assertFalse(Budget.objects.filter(user_id=alice.pk).exists())
        self.assertFalse(SavingsGoal.objects.filter(user_id=alice.pk).exists())
        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(Alert.objects.count(), 1)
        self.assertEqual(Alert.objects.get().budget.user, bob)


class CsvFieldLimitTests(TestCase):
    def test_cell_over_csv_field_limit_is_a_file_error(self):
        content = (
            b"date,amount,description\n2026-12-01,5.00," + b"x" * 200000 + b"\n"
        )
        uploaded = SimpleUploadedFile("big.csv", content, content_type="text/csv")
        with self.assertRaisesMessage(CSVFileError, "not a valid CSV"):
            parse_transactions_csv(uploaded)