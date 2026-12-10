from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
)

from finance.services.ledger import (
    LedgerService,
    LedgerError,
    UnbalancedTransactionError,
    IdempotencyConflictError,
)


User = get_user_model()


class LedgerServiceTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="ledgeruser@example.com",
            password="TestPassword123!",
        )

        self.salary_account = LedgerAccount.objects.create(
            user=self.user,
            name="Customer Salary Account",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.wallet_account = LedgerAccount.objects.create(
            user=self.user,
            name="Customer Wallet",
            account_type=LedgerAccount.AccountType.WALLET,
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

    def post_simple_transaction(
        self,
        reference="TEST-001",
        idempotency_key="IDEMPOTENCY-001",
        amount=100000,
    ):
        return LedgerService.post_transaction(
            reference=reference,
            idempotency_key=idempotency_key,
            transaction_type=LedgerTransaction.TransactionType.WALLET_ALLOCATION,
            entries=[
                {
                    "account_id": self.salary_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": amount,
                },
                {
                    "account_id": self.wallet_account.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": amount,
                },
            ],
        )

    def test_balanced_transaction_is_posted(self):
        ledger_transaction = LedgerService.post_transaction(
            reference="TEST-001",
            idempotency_key="IDEMPOTENCY-001",
            transaction_type=LedgerTransaction.TransactionType.SALARY_DEPOSIT,
            entries=[
                {
                    "account_id": self.salary_account.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": 10000000,
                },
                {
                    "account_id": self.wallet_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": 10000000,
                },
            ],
        )

        self.assertIsNotNone(ledger_transaction)

        self.assertEqual(
            ledger_transaction.entries.count(),
            2,
        )

        self.assertEqual(
            ledger_transaction.status,
            LedgerTransaction.Status.POSTED,
        )

    def test_unbalanced_transaction_is_rejected(self):
        with self.assertRaises(UnbalancedTransactionError):
            LedgerService.post_transaction(
                reference="TEST-002",
                idempotency_key="IDEMPOTENCY-002",
                transaction_type=LedgerTransaction.TransactionType.SALARY_DEPOSIT,
                entries=[
                    {
                        "account_id": self.salary_account.id,
                        "direction": LedgerEntry.Direction.DEBIT,
                        "amount_minor": 100000,
                    },
                    {
                        "account_id": self.wallet_account.id,
                        "direction": LedgerEntry.Direction.CREDIT,
                        "amount_minor": 50000,
                    },
                ],
            )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            0,
        )

    def test_duplicate_idempotency_key_does_not_duplicate(self):
        entries = [
            {
                "account_id": self.salary_account.id,
                "direction": LedgerEntry.Direction.CREDIT,
                "amount_minor": 500000,
            },
            {
                "account_id": self.wallet_account.id,
                "direction": LedgerEntry.Direction.DEBIT,
                "amount_minor": 500000,
            },
        ]

        first = LedgerService.post_transaction(
            reference="TEST-003",
            idempotency_key="IDEMPOTENCY-003",
            transaction_type=LedgerTransaction.TransactionType.SALARY_DEPOSIT,
            entries=entries,
        )

        second = LedgerService.post_transaction(
            reference="TEST-003",
            idempotency_key="IDEMPOTENCY-003",
            transaction_type=LedgerTransaction.TransactionType.SALARY_DEPOSIT,
            entries=entries,
        )

        self.assertEqual(first.id, second.id)

        self.assertEqual(
            LedgerTransaction.objects.count(),
            1,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            2,
        )

    def test_idempotency_key_reuse_with_different_data_is_rejected(self):
        self.post_simple_transaction(
            reference="TEST-004",
            idempotency_key="IDEMPOTENCY-004",
            amount=100000,
        )

        with self.assertRaises(IdempotencyConflictError):
            self.post_simple_transaction(
                reference="TEST-004",
                idempotency_key="IDEMPOTENCY-004",
                amount=200000,
            )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            1,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            2,
        )

    def test_wallet_balance_is_calculated(self):
        self.post_simple_transaction(
            reference="TEST-005",
            idempotency_key="IDEMPOTENCY-005",
            amount=300000,
        )

        balance = LedgerService.get_account_balance(
            self.wallet_account.id
        )

        self.assertEqual(balance, 300000)

    def test_debit_normal_account_balance_is_calculated(self):
        system_account = LedgerAccount.objects.create(
            name="Platform Clearing",
            account_type=LedgerAccount.AccountType.PLATFORM_CLEARING,
            normal_balance=LedgerAccount.NormalBalance.DEBIT,
            is_system=True,
        )

        LedgerService.post_transaction(
            reference="TEST-006",
            idempotency_key="IDEMPOTENCY-006",
            transaction_type=LedgerTransaction.TransactionType.SALARY_DEPOSIT,
            entries=[
                {
                    "account_id": system_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": 750000,
                },
                {
                    "account_id": self.salary_account.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": 750000,
                },
            ],
        )

        balance = LedgerService.get_account_balance(
            system_account.id
        )

        self.assertEqual(balance, 750000)

    def test_transaction_cannot_combine_different_customer_accounts(self):
        another_user = User.objects.create_user(
            email="anotheruser@example.com",
            password="TestPassword123!",
        )

        another_account = LedgerAccount.objects.create(
            user=another_user,
            name="Another Customer Wallet",
            account_type=LedgerAccount.AccountType.WALLET,
            is_system=False,
        )

        with self.assertRaises(ValidationError):
            LedgerService.post_transaction(
                reference="TEST-007",
                idempotency_key="IDEMPOTENCY-007",
                transaction_type=LedgerTransaction.TransactionType.WALLET_ALLOCATION,
                entries=[
                    {
                        "account_id": self.salary_account.id,
                        "direction": LedgerEntry.Direction.DEBIT,
                        "amount_minor": 100000,
                    },
                    {
                        "account_id": another_account.id,
                        "direction": LedgerEntry.Direction.CREDIT,
                        "amount_minor": 100000,
                    },
                ],
            )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            0,
        )

    def test_ledger_entry_cannot_be_updated_or_deleted(self):
        ledger_transaction = self.post_simple_transaction()

        entry = ledger_transaction.entries.first()

        entry.amount_minor = 200000

        with self.assertRaises(ValidationError):
            entry.save()

        with self.assertRaises(ValidationError):
            entry.delete()

        with self.assertRaises(ValidationError):
            LedgerEntry.objects.filter(
                id=entry.id
            ).update(amount_minor=300000)

        with self.assertRaises(ValidationError):
            LedgerEntry.objects.filter(
                id=entry.id
            ).delete()

    def test_ledger_transaction_cannot_be_modified_or_deleted_directly(self):
        ledger_transaction = self.post_simple_transaction()

        ledger_transaction.description = "Modified description"

        with self.assertRaises(ValidationError):
            ledger_transaction.save()

        with self.assertRaises(ValidationError):
            ledger_transaction.delete()

        with self.assertRaises(ValidationError):
            LedgerTransaction.objects.filter(
                id=ledger_transaction.id
            ).update(description="Modified description")

    def test_transaction_reversal_creates_opposite_entries(self):
        original = self.post_simple_transaction(
            reference="ORIGINAL-001",
            idempotency_key="ORIGINAL-IDEMPOTENCY-001",
            amount=500000,
        )

        original_entries_before = list(
            original.entries.order_by("id").values_list(
                "account_id",
                "direction",
                "amount_minor",
            )
        )

        reversal = LedgerService.reverse_transaction(
            transaction_id=original.id,
            reference="REVERSAL-001",
            idempotency_key="REVERSAL-IDEMPOTENCY-001",
        )

        original.refresh_from_db()

        self.assertEqual(
            original.status,
            LedgerTransaction.Status.REVERSED,
        )

        self.assertEqual(
            reversal.transaction_type,
            LedgerTransaction.TransactionType.REVERSAL,
        )

        self.assertEqual(
            reversal.entries.count(),
            2,
        )

        original_entries_after = list(
            original.entries.order_by("id").values_list(
                "account_id",
                "direction",
                "amount_minor",
            )
        )

        self.assertEqual(
            original_entries_before,
            original_entries_after,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.wallet_account.id
            ),
            0,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_account.id
            ),
            0,
        )

    def test_reversal_retry_does_not_create_duplicate(self):
        original = self.post_simple_transaction(
            reference="ORIGINAL-002",
            idempotency_key="ORIGINAL-IDEMPOTENCY-002",
        )

        first_reversal = LedgerService.reverse_transaction(
            transaction_id=original.id,
            reference="REVERSAL-002",
            idempotency_key="REVERSAL-IDEMPOTENCY-002",
        )

        second_reversal = LedgerService.reverse_transaction(
            transaction_id=original.id,
            reference="REVERSAL-002",
            idempotency_key="REVERSAL-IDEMPOTENCY-002",
        )

        self.assertEqual(
            first_reversal.id,
            second_reversal.id,
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            2,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            4,
        )

    def test_transaction_cannot_be_reversed_twice_with_new_key(self):
        original = self.post_simple_transaction(
            reference="ORIGINAL-003",
            idempotency_key="ORIGINAL-IDEMPOTENCY-003",
        )

        LedgerService.reverse_transaction(
            transaction_id=original.id,
            reference="REVERSAL-003",
            idempotency_key="REVERSAL-IDEMPOTENCY-003",
        )

        with self.assertRaises(LedgerError):
            LedgerService.reverse_transaction(
                transaction_id=original.id,
                reference="REVERSAL-004",
                idempotency_key="REVERSAL-IDEMPOTENCY-004",
            )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            2,
        )

    def test_account_statement_includes_reversal_history(self):
        original = self.post_simple_transaction(
            reference="ORIGINAL-004",
            idempotency_key="ORIGINAL-IDEMPOTENCY-004",
        )

        LedgerService.reverse_transaction(
            transaction_id=original.id,
            reference="REVERSAL-005",
            idempotency_key="REVERSAL-IDEMPOTENCY-005",
        )

        statement = LedgerService.get_account_statement(
            self.wallet_account.id
        )

        self.assertEqual(statement.count(), 2)

        transaction_types = list(
            statement.values_list(
                "transaction__transaction_type",
                flat=True,
            )
        )

        self.assertIn(
            LedgerTransaction.TransactionType.WALLET_ALLOCATION,
            transaction_types,
        )

        self.assertIn(
            LedgerTransaction.TransactionType.REVERSAL,
            transaction_types,
        )