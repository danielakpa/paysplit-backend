from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from finance.models import (
    Beneficiary,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)
from finance.services.ledger import LedgerService


User = get_user_model()


class CustomerDashboardAPITests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="dashboard@example.com",
            password="StrongPass123!",
        )
        self.other_user = User.objects.create_user(
            email="otherdashboard@example.com",
            password="StrongPass123!",
        )

        self.client = APIClient()
        self.client.force_authenticate(self.user)

        self.url = "/api/finance/dashboard/"

        self.clearing_account = LedgerAccount.objects.create(
            name="Dashboard test clearing",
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
        normal_balance=LedgerAccount.NormalBalance.CREDIT,
    ):
        return LedgerAccount.objects.create(
            user=user,
            name=name,
            account_type=account_type,
            currency="NGN",
            normal_balance=normal_balance,
            is_system=False,
        )

    def post_ledger_transaction(
        self,
        reference,
        idempotency_key,
        transaction_type,
        debit_account,
        credit_account,
        amount_minor,
        description="Dashboard test transaction",
    ):
        return LedgerService.post_transaction(
            reference=reference,
            idempotency_key=idempotency_key,
            transaction_type=transaction_type,
            description=description,
            entries=[
                {
                    "account_id": debit_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": amount_minor,
                },
                {
                    "account_id": credit_account.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": amount_minor,
                },
            ],
        )

    def create_salary_account(self, user=None):
        user = user or self.user

        ledger = self.create_customer_account(
            user=user,
            name="Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
        )

        return SalaryAccount.objects.create(
            user=user,
            provider="TEST_PROVIDER",
            provider_account_id=f"salary-provider-{user.id}",
            account_number=f"000000{user.id:04d}",
            account_name="Dashboard Customer",
            bank_name="Test Bank",
            bank_code="000",
            currency="NGN",
            ledger_account=ledger,
            status=SalaryAccount.Status.ACTIVE,
        )

    def create_salary_deposit(
        self,
        salary_account,
        amount_minor,
        reference,
        status=SalaryDeposit.Status.CONFIRMED,
        post_to_ledger=True,
    ):
        ledger_transaction = None

        if post_to_ledger:
            ledger_transaction = self.post_ledger_transaction(
                reference=f"ledger-{reference}",
                idempotency_key=f"idem-{reference}",
                transaction_type=LedgerTransaction.TransactionType.SALARY_DEPOSIT,
                debit_account=self.clearing_account,
                credit_account=salary_account.ledger_account,
                amount_minor=amount_minor,
                description="Salary deposit",
            )

        return SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="TEST_PROVIDER",
            provider_reference=reference,
            amount_minor=amount_minor,
            currency="NGN",
            status=status,
            ledger_transaction=ledger_transaction,
        )

    def test_dashboard_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_dashboard_returns_expected_sections(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        for key in (
            "summary",
            "salary_account",
            "wallets",
            "beneficiaries",
            "split_rules",
            "allocations",
            "split_executions",
            "recent_transactions",
        ):
            self.assertIn(key, response.data)

    def test_dashboard_handles_customer_without_financial_records(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["salary_account"])
        self.assertEqual(response.data["wallets"], [])
        self.assertEqual(
            response.data["summary"]["salary_received_total_minor"],
            0,
        )
        self.assertEqual(
            response.data["summary"]["salary_account_balance_minor"],
            0,
        )
        self.assertEqual(
            response.data["summary"]["total_wallet_balance_minor"],
            0,
        )

    def test_only_confirmed_salary_deposits_count_as_received(self):
        salary_account = self.create_salary_account()

        self.create_salary_deposit(
            salary_account,
            500000,
            "confirmed-salary-1",
        )

        self.create_salary_deposit(
            salary_account,
            200000,
            "pending-salary-1",
            status=SalaryDeposit.Status.PENDING,
            post_to_ledger=False,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["summary"]["salary_received_total_minor"],
            500000,
        )

    def test_salary_account_balance_comes_from_the_ledger(self):
        salary_account = self.create_salary_account()

        self.create_salary_deposit(
            salary_account,
            750000,
            "salary-ledger-balance",
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["summary"]["salary_account_balance_minor"],
            750000,
        )
        self.assertEqual(
            response.data["salary_account"]["balance_minor"],
            750000,
        )

    def test_dashboard_returns_customer_wallet_balances(self):
        wallet_ledger = self.create_customer_account(
            user=self.user,
            name="Emergency Wallet Ledger",
            account_type=LedgerAccount.AccountType.WALLET,
        )

        wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency Fund",
            category=Wallet.Category.EMERGENCY,
            ledger_account=wallet_ledger,
        )

        self.post_ledger_transaction(
            reference="wallet-dashboard-credit",
            idempotency_key="wallet-dashboard-credit-idem",
            transaction_type=LedgerTransaction.TransactionType.WALLET_ALLOCATION,
            debit_account=self.clearing_account,
            credit_account=wallet_ledger,
            amount_minor=300000,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["wallets"]), 1)
        self.assertEqual(response.data["wallets"][0]["id"], wallet.id)
        self.assertEqual(
            response.data["wallets"][0]["balance_minor"],
            300000,
        )
        self.assertEqual(
            response.data["summary"]["total_wallet_balance_minor"],
            300000,
        )

    def test_dashboard_does_not_include_another_users_wallets(self):
        Wallet.objects.create(
            user=self.other_user,
            name="Private Wallet",
            category=Wallet.Category.SAVINGS,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["wallets"], [])

    def test_dashboard_counts_only_current_users_beneficiaries(self):
        Beneficiary.objects.create(
            user=self.user,
            name="My Beneficiary",
            category="FAMILY",
            bank_name="Test Bank",
            bank_code="001",
            account_number="1234567890",
            status=Beneficiary.Status.VERIFIED,
        )

        Beneficiary.objects.create(
            user=self.other_user,
            name="Other Beneficiary",
            category="FAMILY",
            bank_name="Test Bank",
            bank_code="001",
            account_number="9876543210",
            status=Beneficiary.Status.VERIFIED,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["beneficiaries"]["total"], 1)
        self.assertEqual(response.data["beneficiaries"]["verified"], 1)

    def test_dashboard_counts_active_and_inactive_split_rules(self):
        wallet = Wallet.objects.create(
            user=self.user,
            name="Rule Wallet",
            category=Wallet.Category.SAVINGS,
        )

        SplitRule.objects.create(
            user=self.user,
            wallet=wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
            is_active=True,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["split_rules"]["total"], 1)
        self.assertEqual(response.data["split_rules"]["active"], 1)
        self.assertEqual(response.data["split_rules"]["inactive"], 0)

    def test_dashboard_reports_allocation_statuses_for_current_user(self):
        salary_account = self.create_salary_account()

        deposit = self.create_salary_deposit(
            salary_account,
            500000,
            "allocation-dashboard-salary",
        )

        wallet = Wallet.objects.create(
            user=self.user,
            name="Allocation Wallet",
            category=Wallet.Category.SAVINGS,
        )

        rule = SplitRule.objects.create(
            user=self.user,
            wallet=wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        execution = SplitExecution.objects.create(
            deposit=deposit,
            total_salary_minor=500000,
            total_allocated_minor=100000,
            status=SplitExecution.Status.PENDING,
        )

        SplitAllocation.objects.create(
            execution=execution,
            rule=rule,
            amount_minor=100000,
            status=SplitAllocation.Status.PENDING,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["allocations"]["total"], 1)
        self.assertEqual(response.data["allocations"]["pending"], 1)
        self.assertEqual(
            response.data["allocations"]["pending_amount_minor"],
            100000,
        )

    def test_dashboard_includes_recent_customer_ledger_transactions(self):
        salary_account = self.create_salary_account()

        self.create_salary_deposit(
            salary_account,
            450000,
            "recent-dashboard-salary",
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["recent_transactions"]), 1)

        recent = response.data["recent_transactions"][0]

        self.assertEqual(
            recent["type"],
            LedgerTransaction.TransactionType.SALARY_DEPOSIT,
        )
        self.assertEqual(len(recent["entries"]), 1)
        self.assertEqual(
            recent["entries"][0]["account_type"],
            LedgerAccount.AccountType.SALARY_COLLECTION,
        )

    def test_recent_transactions_do_not_expose_other_users_records(self):
        other_salary_account = self.create_salary_account(
            user=self.other_user
        )

        self.create_salary_deposit(
            other_salary_account,
            900000,
            "other-customer-salary",
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["recent_transactions"], [])