from django.contrib.auth import get_user_model
from django.core import signing
from django.test import TestCase
from django.urls import reverse

from rest_framework.test import APIClient

from finance.models import (
    LedgerAccount,
    SalaryAccount,
    SalaryDeposit,
    SplitExecution,
)
from users.models import KYCVerification


User = get_user_model()


class PRDFinancialEligibilityTests(TestCase):
    """
    PRD financial eligibility and user protection tests.

    These tests verify that the API enforces KYC eligibility
    independently of frontend restrictions.
    """

    def setUp(self):
        self.client = APIClient()

        self.user = User.objects.create_user(
            email="eligibility@example.com",
            password="TestPassword123!",
            first_name="Eligibility",
            last_name="Tester",
            country="NG",
        )

        self.client.force_authenticate(
            user=self.user
        )

        self.salary_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Eligibility Salary Collection",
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

        self.deposit = SalaryDeposit.objects.create(
            salary_account=self.salary_account,
            provider="TEST_PROVIDER",
            provider_reference="ELIGIBILITY-SALARY-001",
            amount_minor=10_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        self.preview_url = reverse(
            "salary-split-preview",
            kwargs={
                "deposit_id": self.deposit.pk,
            },
        )

        self.run_url = reverse(
            "manual-salary-split",
            kwargs={
                "deposit_id": self.deposit.pk,
            },
        )

    # --------------------------------------------------
    # TEST HELPERS
    # --------------------------------------------------

    def create_kyc(self, status):
        return KYCVerification.objects.update_or_create(
            user=self.user,
            defaults={
                "document_type": KYCVerification.DocumentType.BVN,
                "masked_document_number": "*******1234",
                "provider": "TEST_PROVIDER",
                "status": status,
            },
        )[0]

    def create_confirmation_token(self):
        """
        Create a correctly signed token for this user
        and deposit.

        The preview fingerprint is deliberately irrelevant:
        the eligibility check must reject the request before
        execution can proceed.
        """

        return signing.dumps(
            {
                "deposit_id": self.deposit.pk,
                "user_id": self.user.pk,
                "preview_fingerprint": "eligibility-test",
            },
            salt="finance.manual_salary_split_confirmation",
            compress=True,
        )

    # --------------------------------------------------
    # SALARY SPLIT PREVIEW ELIGIBILITY
    # --------------------------------------------------

    def test_preview_rejects_user_without_kyc(self):
        response = self.client.get(
            self.preview_url
        )

        self.assertEqual(
            response.status_code,
            400,
        )

        self.assertIn(
            "KYC",
            response.data["error"],
        )

    def test_preview_rejects_pending_kyc(self):
        self.create_kyc(
            KYCVerification.Status.PENDING
        )

        response = self.client.get(
            self.preview_url
        )

        self.assertEqual(
            response.status_code,
            400,
        )

        self.assertIn(
            "KYC",
            response.data["error"],
        )

    def test_preview_rejects_rejected_kyc(self):
        self.create_kyc(
            KYCVerification.Status.REJECTED
        )

        response = self.client.get(
            self.preview_url
        )

        self.assertEqual(
            response.status_code,
            400,
        )

        self.assertIn(
            "KYC",
            response.data["error"],
        )

    # --------------------------------------------------
    # MANUAL EXECUTION ELIGIBILITY
    # --------------------------------------------------

    def test_execution_rejects_user_without_kyc(self):
        response = self.client.post(
            self.run_url,
            {
                "confirmation_token": (
                    self.create_confirmation_token()
                ),
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            400,
        )

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

    def test_execution_rejects_pending_kyc(self):
        self.create_kyc(
            KYCVerification.Status.PENDING
        )

        response = self.client.post(
            self.run_url,
            {
                "confirmation_token": (
                    self.create_confirmation_token()
                ),
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            400,
        )

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )

    def test_execution_rejects_rejected_kyc(self):
        self.create_kyc(
            KYCVerification.Status.REJECTED
        )

        response = self.client.post(
            self.run_url,
            {
                "confirmation_token": (
                    self.create_confirmation_token()
                ),
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            400,
        )

        self.assertFalse(
            SplitExecution.objects.filter(
                deposit=self.deposit,
            ).exists()
        )