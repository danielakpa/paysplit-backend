
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from rest_framework.test import APIClient

from users.models import KYCVerification

from finance.models import (
    LedgerAccount,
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


class ManualSalaryProcessingTests(TestCase):

    def setUp(self):

        self.client = APIClient()

        self.user = User.objects.create_user(
            email="manual@example.com",
            password="TestPassword123!",
            first_name="Manual",
            last_name="Tester",
        )

        KYCVerification.objects.create(
            user=self.user,
            document_type=KYCVerification.DocumentType.BVN,
            masked_document_number="*******1234",
            provider="TEST_PROVIDER",
            status=KYCVerification.Status.APPROVED,
        )

        self.salary_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Customer Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="TEST_PROVIDER",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        self.wallet_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Savings Wallet",
            account_type=LedgerAccount.AccountType.WALLET,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.wallet = Wallet.objects.create(
            user=self.user,
            name="Savings",
            currency="NGN",
            status=Wallet.Status.ACTIVE,
            ledger_account=self.wallet_ledger,
        )

        self.deposit = SalaryDeposit.objects.create(
            salary_account=self.salary_account,
            provider="TEST_PROVIDER",
            provider_reference="MANUAL-SALARY-001",
            amount_minor=10_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        self.preview_url = reverse(
            "salary-split-preview",
            kwargs={"deposit_id": self.deposit.id},
        )

        self.run_url = reverse(
            "manual-salary-split",
            kwargs={"deposit_id": self.deposit.id},
        )

        self.client.force_authenticate(user=self.user)

    # --------------------------------------------------
    # HELPERS
    # --------------------------------------------------

    def create_wallet_rule(self, amount):

        return SplitRule.objects.create(
            user=self.user,
            wallet=self.wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=amount,
            percentage=None,
            priority=1,
        )

    def get_confirmation_token(self):

        response = self.client.get(self.preview_url)

        self.assertEqual(
            response.status_code,
            200,
            response.data,
        )

        return response.data["confirmation_token"]

    def post_confirmed_split(self, url=None):

        confirmation_token = self.get_confirmation_token()

        return self.client.post(
            url or self.run_url,
            {
                "confirmation_token": confirmation_token,
            },
            format="json",
        )

    # --------------------------------------------------
    # AUTHENTICATION
    # --------------------------------------------------

    def test_preview_requires_authentication(self):

        self.client.force_authenticate(user=None)

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 401)

    def test_manual_execution_requires_authentication(self):

        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.run_url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    # --------------------------------------------------
    # PREVIEW
    # --------------------------------------------------

    def test_preview_returns_proposed_allocations(self):

        self.create_wallet_rule(2_000_000)

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 200)

        self.assertTrue(response.data["success"])

        self.assertEqual(
            response.data["salary_minor"],
            10_000_000,
        )

        self.assertEqual(
            response.data["remaining_minor"],
            8_000_000,
        )

        self.assertEqual(
            response.data["allocations"][0]["amount_minor"],
            2_000_000,
        )

    def test_preview_returns_confirmation_token(self):

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.data["confirmation_token"]
        )

        self.assertEqual(
            response.data["confirmation_expires_in"],
            600,
        )

    def test_preview_does_not_create_execution(self):

        self.create_wallet_rule(2_000_000)

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

    def test_preview_does_not_post_salary_to_ledger(self):

        self.create_wallet_rule(2_000_000)

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 200)

        self.deposit.refresh_from_db()

        self.assertIsNone(
            self.deposit.ledger_transaction_id
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            0,
        )

    def test_preview_rejects_unconfirmed_deposit(self):

        self.deposit.status = SalaryDeposit.Status.PENDING
        self.deposit.save(update_fields=["status"])

        response = self.client.get(self.preview_url)

        self.assertEqual(response.status_code, 400)

    def test_preview_rejects_another_users_deposit(self):

        other_user = User.objects.create_user(
            email="other@example.com",
            password="TestPassword123!",
            first_name="Other",
            last_name="User",
        )

        other_ledger = LedgerAccount.objects.create(
            user=other_user,
            name="Other Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        other_salary_account = SalaryAccount.objects.create(
            user=other_user,
            provider="TEST_PROVIDER",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=other_ledger,
        )

        other_deposit = SalaryDeposit.objects.create(
            salary_account=other_salary_account,
            provider="TEST_PROVIDER",
            provider_reference="OTHER-SALARY-001",
            amount_minor=5_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        url = reverse(
            "salary-split-preview",
            kwargs={"deposit_id": other_deposit.id},
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    # --------------------------------------------------
    # CONFIRMATION REQUIREMENTS
    # --------------------------------------------------

    def test_run_now_rejects_missing_confirmation_token(self):

        response = self.client.post(
            self.run_url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.assertIn("confirmation token", response.data["error"].lower())

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

    def test_run_now_rejects_invalid_confirmation_token(self):

        response = self.client.post(
            self.run_url,
            {
                "confirmation_token": "invalid-token",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

    def test_run_now_rejects_changed_split_rules(self):

        rule = self.create_wallet_rule(2_000_000)

        confirmation_token = self.get_confirmation_token()

        rule.amount_minor = 3_000_000
        rule.save(update_fields=["amount_minor"])

        response = self.client.post(
            self.run_url,
            {
                "confirmation_token": confirmation_token,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 409)

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            0,
        )

    # --------------------------------------------------
    # MANUAL EXECUTION
    # --------------------------------------------------

    def test_run_now_creates_execution(self):

        self.create_wallet_rule(2_000_000)

        response = self.post_confirmed_split()

        self.assertEqual(
            response.status_code,
            200,
            response.data,
        )

        self.assertTrue(response.data["success"])

        self.assertTrue(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

    def test_run_now_processes_wallet_allocation(self):

        self.create_wallet_rule(2_000_000)

        response = self.post_confirmed_split()

        self.assertEqual(
            response.status_code,
            200,
            response.data,
        )

        execution = SplitExecution.objects.get(
            deposit=self.deposit,
        )

        allocation = SplitAllocation.objects.get(
            execution=execution,
        )

        self.assertEqual(
            allocation.status,
            SplitAllocation.Status.SUCCESSFUL,
        )

        self.assertEqual(
            allocation.amount_minor,
            2_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.wallet_ledger.id
            ),
            2_000_000,
        )

    def test_repeated_run_now_does_not_create_duplicate_execution(self):

        self.create_wallet_rule(2_000_000)

        confirmation_token = self.get_confirmation_token()

        first_response = self.client.post(
            self.run_url,
            {
                "confirmation_token": confirmation_token,
            },
            format="json",
        )

        second_response = self.client.post(
            self.run_url,
            {
                "confirmation_token": confirmation_token,
            },
            format="json",
        )

        self.assertEqual(
            first_response.status_code,
            200,
            first_response.data,
        )

        self.assertEqual(
            second_response.status_code,
            200,
            second_response.data,
        )

        self.assertEqual(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).count(),
            1,
        )

        execution = SplitExecution.objects.get(
            deposit=self.deposit,
        )

        self.assertEqual(
            execution.allocations.count(),
            1,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.wallet_ledger.id
            ),
            2_000_000,
        )

    def test_run_now_rejects_another_users_deposit(self):

        other_user = User.objects.create_user(
            email="another@example.com",
            password="TestPassword123!",
            first_name="Another",
            last_name="User",
        )

        other_ledger = LedgerAccount.objects.create(
            user=other_user,
            name="Other Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        other_salary_account = SalaryAccount.objects.create(
            user=other_user,
            provider="TEST_PROVIDER",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=other_ledger,
        )

        other_deposit = SalaryDeposit.objects.create(
            salary_account=other_salary_account,
            provider="TEST_PROVIDER",
            provider_reference="OTHER-SALARY-002",
            amount_minor=5_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        url = reverse(
            "manual-salary-split",
            kwargs={"deposit_id": other_deposit.id},
        )

        response = self.client.post(
            url,
            {
                "confirmation_token": self.get_confirmation_token(),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=other_deposit,
            ).exists()
        )
