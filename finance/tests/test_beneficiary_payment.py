
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from users.models import KYCVerification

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
)
from finance.providers.base import PaymentProviderUnavailable

from finance.services.execution import FinancialExecutionService
from finance.services.ledger import LedgerService

from finance.services.beneficiary_payment import (
    BeneficiaryPaymentError,
    BeneficiaryPaymentService,
)


User = get_user_model()


class BeneficiaryPaymentTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="beneficiary@example.com",
            password="TestPassword123!",
            first_name="Beneficiary",
            last_name="Tester",
            country="NG",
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
            provider="SANDBOX",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        self.deposit = SalaryDeposit.objects.create(
            salary_account=self.salary_account,
            provider="SANDBOX",
            provider_reference="BENEFICIARY-SALARY-001",
            amount_minor=10_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        self.beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="Test Beneficiary",
            bank_name="Test Bank",
            bank_code="000001",
            account_number="0123456789",
            currency="NGN",
            status=Beneficiary.Status.VERIFIED,
        )

        self.rule = SplitRule.objects.create(
            user=self.user,
            beneficiary=self.beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=2_000_000,
            percentage=None,
            priority=1,
        )

        self.execution = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        self.allocation = SplitAllocation.objects.get(
            execution=self.execution,
            rule=self.rule,
        )

        self.provider = Mock()
        self.provider.provider_name = "SANDBOX"

        self.provider.initiate_transfer.return_value = {
            "provider_reference": "sandbox-transfer-001",
            "status": "PENDING",
            "amount_minor": 2_000_000,
            "currency": "NGN",
        }

    # --------------------------------------------------
    # HELPERS
    # --------------------------------------------------

    def initiate_payment(self):
        with patch(
            "finance.services.beneficiary_payment."
            "PaymentProviderRouter.get_provider_by_name"
        ) as get_provider:

            get_provider.return_value = self.provider

            attempt = (
                BeneficiaryPaymentService.initiate_beneficiary_payment(
                    self.allocation.id,
                    self.user,
                )
            )

        return attempt

    def get_system_account(self, account_type):
        return LedgerAccount.objects.get(
            account_type=account_type,
            currency="NGN",
            is_system=True,
        )

    # --------------------------------------------------
    # PAYMENT INITIATION
    # --------------------------------------------------

    def test_beneficiary_payment_creates_pending_attempt(self):
        attempt = self.initiate_payment()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )

        self.assertEqual(attempt.amount_minor, 2_000_000)
        self.assertEqual(attempt.currency, "NGN")
        self.assertEqual(attempt.provider, "SANDBOX")
        self.assertEqual(
            attempt.provider_reference,
            "sandbox-transfer-001",
        )

        self.assertEqual(PaymentAttempt.objects.count(), 1)

        self.provider.initiate_transfer.assert_called_once()

        self.allocation.refresh_from_db()

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.PENDING,
        )

    # --------------------------------------------------
    # DUPLICATE INITIATION PROTECTION
    # --------------------------------------------------

    def test_repeated_initiation_does_not_create_duplicate_attempts(self):
        first = self.initiate_payment()
        second = self.initiate_payment()

        self.assertEqual(first.id, second.id)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

        self.provider.initiate_transfer.assert_called_once()

    # --------------------------------------------------
    # SUCCESSFUL BENEFICIARY TRANSFER
    # --------------------------------------------------

    def test_successful_transfer_settles_reserved_funds(self):
        attempt = self.initiate_payment()

        result = BeneficiaryPaymentService.process_transfer_update(
            provider_name="SANDBOX",
            provider_reference=attempt.provider_reference,
            status="SUCCESSFUL",
            amount_minor=2_000_000,
            currency="NGN",
        )

        attempt.refresh_from_db()
        self.allocation.refresh_from_db()
        self.execution.refresh_from_db()

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(result.id, attempt.id)

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

        self.assertIsNotNone(attempt.completed_at)

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.SUCCESSFUL,
        )

        self.assertEqual(
            self.execution.status,
            SplitExecution.Status.SUCCESSFUL,
        )

        self.assertEqual(
            LedgerService.get_account_balance(payable_account.id),
            0,
        )

        self.assertEqual(
            LedgerService.get_account_balance(self.salary_ledger.id),
            8_000_000,
        )

    # --------------------------------------------------
    # FAILED BENEFICIARY TRANSFER
    # --------------------------------------------------

    def test_failed_transfer_releases_reserved_funds(self):
        attempt = self.initiate_payment()

        BeneficiaryPaymentService.process_transfer_update(
            provider_name="SANDBOX",
            provider_reference=attempt.provider_reference,
            status="FAILED",
            amount_minor=2_000_000,
            currency="NGN",
        )

        attempt.refresh_from_db()
        self.allocation.refresh_from_db()
        self.execution.refresh_from_db()

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.FAILED,
        )

        self.assertIsNotNone(attempt.completed_at)

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.FAILED,
        )

        self.assertEqual(
            self.execution.status,
            SplitExecution.Status.FAILED,
        )

        self.assertEqual(
            LedgerService.get_account_balance(self.salary_ledger.id),
            10_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(payable_account.id),
            0,
        )

    # --------------------------------------------------
    # DUPLICATE SETTLEMENT PROTECTION
    # --------------------------------------------------

    def test_duplicate_success_update_does_not_duplicate_ledger_entries(self):
        attempt = self.initiate_payment()

        first = BeneficiaryPaymentService.process_transfer_update(
            provider_name="SANDBOX",
            provider_reference=attempt.provider_reference,
            status="SUCCESSFUL",
            amount_minor=2_000_000,
            currency="NGN",
        )

        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        second = BeneficiaryPaymentService.process_transfer_update(
            provider_name="SANDBOX",
            provider_reference=attempt.provider_reference,
            status="SUCCESSFUL",
            amount_minor=2_000_000,
            currency="NGN",
        )

        self.assertEqual(first.id, second.id)

        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )

    # --------------------------------------------------
    # INVALID PROVIDER UPDATE
    # --------------------------------------------------

    def test_provider_amount_mismatch_is_rejected(self):
        attempt = self.initiate_payment()

        with self.assertRaises(BeneficiaryPaymentError):
            BeneficiaryPaymentService.process_transfer_update(
                provider_name="SANDBOX",
                provider_reference=attempt.provider_reference,
                status="SUCCESSFUL",
                amount_minor=1_000_000,
                currency="NGN",
            )

        attempt.refresh_from_db()
        self.allocation.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.PENDING,
        )

    # --------------------------------------------------
    # AUTHORIZATION
    # --------------------------------------------------

    def test_another_user_cannot_initiate_beneficiary_payment(self):
        another_user = User.objects.create_user(
            email="another@example.com",
            password="TestPassword123!",
            first_name="Another",
            last_name="User",
        )

        with self.assertRaises(BeneficiaryPaymentError):
            BeneficiaryPaymentService.initiate_beneficiary_payment(
                self.allocation.id,
                another_user,
            )

        self.assertEqual(PaymentAttempt.objects.count(), 0)

    # --------------------------------------------------
    # UNCERTAIN PROVIDER RESPONSE
    # --------------------------------------------------

    def test_provider_timeout_marks_attempt_unknown(self):
        self.provider.initiate_transfer.side_effect = PaymentProviderUnavailable(
            "Simulated provider timeout"
        )

        with patch(
            "finance.services.beneficiary_payment."
            "PaymentProviderRouter.get_provider_by_name"
        ) as get_provider:

            get_provider.return_value = self.provider

            attempt = (
                BeneficiaryPaymentService.initiate_beneficiary_payment(
                    self.allocation.id,
                    self.user,
                )
            )

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.UNKNOWN,
        )

        self.assertIsNone(attempt.provider_reference)

        self.allocation.refresh_from_db()

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.PENDING,
        )

        self.assertEqual(PaymentAttempt.objects.count(), 1)

    # --------------------------------------------------
    # INVALID PROVIDER RESPONSE
    # --------------------------------------------------

    def test_missing_provider_reference_marks_attempt_unknown(self):
        self.provider.initiate_transfer.return_value = {
            "provider_reference": "",
            "status": "PENDING",
            "amount_minor": 2_000_000,
            "currency": "NGN",
        }

        attempt = self.initiate_payment()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.UNKNOWN,
        )

        self.assertIsNone(attempt.provider_reference)

        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_invalid_provider_amount_marks_attempt_unknown(self):
        self.provider.initiate_transfer.return_value = {
            "provider_reference": "sandbox-transfer-invalid",
            "status": "PENDING",
            "amount_minor": 1_000_000,
            "currency": "NGN",
        }

        attempt = self.initiate_payment()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.UNKNOWN,
        )

        self.assertEqual(
            attempt.provider_reference,
            "sandbox-transfer-invalid",
        )

    # --------------------------------------------------
    # PROVIDER REFERENCE PROTECTION
    # --------------------------------------------------

    def test_conflicting_provider_reference_is_rejected(self):
        attempt = self.initiate_payment()

        with self.assertRaises(BeneficiaryPaymentError):
            BeneficiaryPaymentService._mark_attempt_unknown(
                attempt_id=attempt.id,
                reason="Conflicting provider reference.",
                provider_reference="different-provider-reference",
            )

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.provider_reference,
            "sandbox-transfer-001",
        )

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )

    # --------------------------------------------------
    # TERMINAL STATUS PROTECTION
    # --------------------------------------------------

    def test_successful_payment_cannot_be_changed_to_failed(self):
        attempt = self.initiate_payment()

        BeneficiaryPaymentService.process_transfer_update(
            provider_name="SANDBOX",
            provider_reference=attempt.provider_reference,
            status="SUCCESSFUL",
            amount_minor=2_000_000,
            currency="NGN",
        )

        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        with self.assertRaises(BeneficiaryPaymentError):
            BeneficiaryPaymentService.process_transfer_update(
                provider_name="SANDBOX",
                provider_reference=attempt.provider_reference,
                status="FAILED",
                amount_minor=2_000_000,
                currency="NGN",
            )

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )

    def test_failed_payment_cannot_be_changed_to_successful(self):
        attempt = self.initiate_payment()

        BeneficiaryPaymentService.process_transfer_update(
            provider_name="SANDBOX",
            provider_reference=attempt.provider_reference,
            status="FAILED",
            amount_minor=2_000_000,
            currency="NGN",
        )

        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        with self.assertRaises(BeneficiaryPaymentError):
            BeneficiaryPaymentService.process_transfer_update(
                provider_name="SANDBOX",
                provider_reference=attempt.provider_reference,
                status="SUCCESSFUL",
                amount_minor=2_000_000,
                currency="NGN",
            )

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.FAILED,
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )
