import csv
from io import StringIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from finance.models import (
    Beneficiary,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentAttempt,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)
from finance.services.ledger import LedgerService


User = get_user_model()


class CustomerTransactionAPITests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="transactions@example.com",
            password="StrongPass123!",
        )
        self.other_user = User.objects.create_user(
            email="other-transactions@example.com",
            password="StrongPass123!",
        )

        self.client = APIClient()
        self.client.force_authenticate(self.user)

        self.list_url = "/api/finance/transactions/"
        self.statement_url = "/api/finance/statement/"

        self.clearing_account = LedgerAccount.objects.create(
            name="Transaction test clearing",
            account_type=LedgerAccount.AccountType.EXTERNAL_CLEARING,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.DEBIT,
            is_system=True,
        )

    def create_customer_account(
        self,
        user,
        name,
        account_type,
    ):
        return LedgerAccount.objects.create(
            user=user,
            name=name,
            account_type=account_type,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

    def post_transaction(
        self,
        user,
        reference,
        amount_minor=500000,
        transaction_type=(
            LedgerTransaction.TransactionType.SALARY_DEPOSIT
        ),
    ):
        customer_account = self.create_customer_account(
            user=user,
            name="Customer salary account",
            account_type=(
                LedgerAccount.AccountType.SALARY_COLLECTION
            ),
        )

        transaction = LedgerService.post_transaction(
            reference=reference,
            idempotency_key=f"idem-{reference}",
            transaction_type=transaction_type,
            description="Transaction API test",
            entries=[
                {
                    "account_id": self.clearing_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": amount_minor,
                },
                {
                    "account_id": customer_account.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": amount_minor,
                },
            ],
        )

        return transaction

    def create_salary_account(self, user=None):
        user = user or self.user

        ledger = self.create_customer_account(
            user=user,
            name="Salary Collection",
            account_type=(
                LedgerAccount.AccountType.SALARY_COLLECTION
            ),
        )

        return SalaryAccount.objects.create(
            user=user,
            provider="TEST_PROVIDER",
            provider_account_id=f"salary-provider-{user.id}",
            account_number=f"000000{user.id:04d}",
            account_name="Transaction Customer",
            bank_name="Test Bank",
            bank_code="000",
            currency="NGN",
            ledger_account=ledger,
            status=SalaryAccount.Status.ACTIVE,
        )

    def create_deposit(self, user=None):
        salary_account = self.create_salary_account(user=user)

        transaction = LedgerService.post_transaction(
            reference=f"salary-ledger-{salary_account.user_id}",
            idempotency_key=(
                f"salary-idem-{salary_account.user_id}"
            ),
            transaction_type=(
                LedgerTransaction.TransactionType.SALARY_DEPOSIT
            ),
            description="Monthly salary",
            entries=[
                {
                    "account_id": self.clearing_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": 500000,
                },
                {
                    "account_id": salary_account.ledger_account_id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": 500000,
                },
            ],
        )

        return SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="TEST_PROVIDER",
            provider_reference=(
                f"salary-provider-reference-{salary_account.user_id}"
            ),
            amount_minor=500000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
            ledger_transaction=transaction,
        )

    def create_payment_attempt(self, status):
        deposit = self.create_deposit()

        beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="Test Beneficiary",
            category="FAMILY",
            bank_name="Test Bank",
            bank_code="001",
            account_number="1234567890",
            status=Beneficiary.Status.VERIFIED,
        )

        rule = SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        execution = SplitExecution.objects.create(
            deposit=deposit,
            status=SplitExecution.Status.PENDING,
            total_salary_minor=500000,
            total_allocated_minor=100000,
        )

        allocation = SplitAllocation.objects.create(
            execution=execution,
            rule=rule,
            amount_minor=100000,
            status=SplitAllocation.Status.PENDING,
        )

        return PaymentAttempt.objects.create(
            allocation=allocation,
            provider="TEST_PROVIDER",
            reference=f"payment-attempt-{status.lower()}",
            idempotency_key=f"payment-idem-{status.lower()}",
            attempt_number=1,
            amount_minor=100000,
            currency="NGN",
            status=status,
            failure_reason=(
                "Provider rejected transfer"
                if status == PaymentAttempt.Status.FAILED
                else ""
            ),
        )

    def test_transaction_history_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 401)

    def test_transaction_history_returns_customer_ledger_activity(self):
        transaction = self.post_transaction(
            self.user,
            "customer-salary-001",
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

        result = response.data["results"][0]

        self.assertEqual(result["id"], transaction.id)
        self.assertEqual(
            result["record_type"],
            "LEDGER_TRANSACTION",
        )
        self.assertEqual(
            result["type"],
            LedgerTransaction.TransactionType.SALARY_DEPOSIT,
        )
        self.assertEqual(result["amount_minor"], 500000)
        self.assertEqual(result["currency"], "NGN")

    def test_transaction_history_does_not_expose_other_users(self):
        self.post_transaction(
            self.other_user,
            "other-customer-salary-001",
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)
        self.assertEqual(response.data["results"], [])

    def test_transaction_detail_returns_customer_transaction(self):
        transaction = self.post_transaction(
            self.user,
            "detail-customer-salary-001",
        )

        response = self.client.get(
            f"{self.list_url}{transaction.id}/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], transaction.id)
        self.assertEqual(
            response.data["reference"],
            transaction.reference,
        )
        self.assertEqual(len(response.data["entries"]), 1)

    def test_customer_cannot_view_another_users_transaction(self):
        transaction = self.post_transaction(
            self.other_user,
            "private-customer-salary-001",
        )

        response = self.client.get(
            f"{self.list_url}{transaction.id}/"
        )

        self.assertEqual(response.status_code, 404)

    def test_receipt_returns_transaction_details(self):
        transaction = self.post_transaction(
            self.user,
            "receipt-salary-001",
        )

        response = self.client.get(
            f"{self.list_url}{transaction.id}/receipt/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["receipt_number"],
            transaction.reference,
        )
        self.assertEqual(
            response.data["amount_minor"],
            500000,
        )
        self.assertEqual(response.data["currency"], "NGN")
        self.assertEqual(len(response.data["entries"]), 1)

    def test_customer_cannot_view_another_users_receipt(self):
        transaction = self.post_transaction(
            self.other_user,
            "private-receipt-001",
        )

        response = self.client.get(
            f"{self.list_url}{transaction.id}/receipt/"
        )

        self.assertEqual(response.status_code, 404)

    def test_statement_downloads_csv(self):
        transaction = self.post_transaction(
            self.user,
            "statement-salary-001",
        )

        response = self.client.get(self.statement_url)

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response["Content-Type"])
        self.assertIn(
            "paysplit-statement.csv",
            response["Content-Disposition"],
        )

        rows = list(csv.DictReader(
            StringIO(response.content.decode("utf-8"))
        ))

        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["reference"],
            transaction.reference,
        )
        self.assertEqual(rows[0]["amount_minor"], "500000")
        self.assertEqual(rows[0]["currency"], "NGN")

    def test_statement_does_not_include_other_users_entries(self):
        self.post_transaction(
            self.other_user,
            "other-statement-salary-001",
        )

        response = self.client.get(self.statement_url)

        rows = list(csv.DictReader(
            StringIO(response.content.decode("utf-8"))
        ))

        self.assertEqual(rows, [])

    def test_transaction_history_filters_by_type(self):
        self.post_transaction(
            self.user,
            "filter-salary-001",
            transaction_type=(
                LedgerTransaction.TransactionType.SALARY_DEPOSIT
            ),
        )

        self.post_transaction(
            self.user,
            "filter-wallet-001",
            transaction_type=(
                LedgerTransaction.TransactionType.WALLET_ALLOCATION
            ),
        )

        response = self.client.get(
            self.list_url,
            {
                "type": (
                    LedgerTransaction.TransactionType.WALLET_ALLOCATION
                )
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["type"],
            LedgerTransaction.TransactionType.WALLET_ALLOCATION,
        )

    def test_invalid_date_filter_returns_bad_request(self):
        response = self.client.get(
            self.list_url,
            {"start_date": "not-a-date"},
        )

        self.assertEqual(response.status_code, 400)

    def test_end_date_before_start_date_returns_bad_request(self):
        response = self.client.get(
            self.list_url,
            {
                "start_date": "2026-12-10",
                "end_date": "2026-12-01",
            },
        )

        self.assertEqual(response.status_code, 400)

    def test_pending_payment_attempt_appears_in_history(self):
        attempt = self.create_payment_attempt(
            PaymentAttempt.Status.PENDING
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)

        attempts = [
            row for row in response.data["results"]
            if row["record_type"] == "PAYMENT_ATTEMPT"
        ]

        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0]["id"], attempt.id)
        self.assertEqual(attempts[0]["status"], "PENDING")
        self.assertEqual(attempts[0]["amount_minor"], 100000)

    def test_unknown_payment_attempt_appears_in_history(self):
        self.create_payment_attempt(
            PaymentAttempt.Status.UNKNOWN
        )

        response = self.client.get(
            self.list_url,
            {"status": PaymentAttempt.Status.UNKNOWN},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["record_type"],
            "PAYMENT_ATTEMPT",
        )

    def test_failed_payment_attempt_appears_with_failure_reason(self):
        self.create_payment_attempt(
            PaymentAttempt.Status.FAILED
        )

        response = self.client.get(
            self.list_url,
            {"status": PaymentAttempt.Status.FAILED},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["failure_reason"],
            "Provider rejected transfer",
        )

    def test_successful_payment_attempt_is_not_duplicated_in_history(self):
        self.create_payment_attempt(
            PaymentAttempt.Status.SUCCESSFUL
        )

        response = self.client.get(
            self.list_url,
            {"type": "BENEFICIARY_TRANSFER_ATTEMPT"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)

    def test_skipped_allocation_appears_in_history(self):
        deposit = self.create_deposit()

        wallet = Wallet.objects.create(
            user=self.user,
            name="Skipped Wallet",
            category=Wallet.Category.SAVINGS,
        )

        rule = SplitRule.objects.create(
            user=self.user,
            wallet=wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=600000,
            priority=1,
        )

        execution = SplitExecution.objects.create(
            deposit=deposit,
            status=SplitExecution.Status.PENDING,
            total_salary_minor=500000,
            total_allocated_minor=0,
        )

        allocation = SplitAllocation.objects.create(
            execution=execution,
            rule=rule,
            amount_minor=0,
            status=SplitAllocation.Status.SKIPPED,
            failure_reason="Insufficient remaining salary",
        )

        response = self.client.get(
            self.list_url,
            {"type": "SKIPPED_ALLOCATION"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

        row = response.data["results"][0]

        self.assertEqual(row["id"], allocation.id)
        self.assertEqual(row["amount_minor"], 0)
        self.assertEqual(row["status"], "SKIPPED")
        self.assertEqual(
            row["failure_reason"],
            "Insufficient remaining salary",
        )

    def test_reversal_is_visible_as_a_separate_ledger_transaction(self):
        original = self.post_transaction(
            self.user,
            "reversal-original-001",
        )

        LedgerService.reverse_transaction(
            transaction_id=original.id,
            reference="reversal-record-001",
            idempotency_key="reversal-idem-001",
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)

        types = {
            row["type"] for row in response.data["results"]
        }

        self.assertIn(
            LedgerTransaction.TransactionType.SALARY_DEPOSIT,
            types,
        )
        self.assertIn(
            LedgerTransaction.TransactionType.REVERSAL,
            types,
        )

    def test_transaction_history_supports_page_size(self):
        for number in range(3):
            self.post_transaction(
                self.user,
                f"pagination-salary-{number}",
            )

        response = self.client.get(
            self.list_url,
            {"page_size": 2},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 3)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertIsNotNone(response.data["next"])