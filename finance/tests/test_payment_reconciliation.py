
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from users.models import KYCVerification

from finance.models import (
    Beneficiary,
    LedgerAccount,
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
    BeneficiaryPaymentService,
)
from finance.services.payment_reconciliation import (
    PaymentReconciliationError,
    PaymentReconciliationService,
)


User = get_user_model()


class PaymentReconciliationTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="reconciliation@example.com",
            password="TestPassword123!",
            first_name="Reconciliation",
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
            provider_reference="RECONCILIATION-SALARY-001",
            amount_minor=10_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        self.beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="Reconciliation Beneficiary",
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
        self.provider.supports_idempotent_transfer_retries = True

    def create_attempt(self, status, provider_reference=None):
        return PaymentAttempt.objects.create(
            allocation=self.allocation,
            provider="SANDBOX",
            reference="beneficiary-payment-reconciliation-test",
            provider_reference=provider_reference,
            idempotency_key="beneficiary-payment-reconciliation-test",
            attempt_number=1,
            amount_minor=2_000_000,
            currency="NGN",
            status=status,
        )

    def reconcile(self, attempt):
        with patch(
            "finance.services.payment_reconciliation."
            "PaymentProviderRouter.get_provider_by_name"
        ) as get_provider:
            get_provider.return_value = self.provider

            return PaymentReconciliationService.reconcile_attempt(
                attempt.id
            )

    def get_system_account(self, account_type):
        return LedgerAccount.objects.get(
            account_type=account_type,
            currency="NGN",
            is_system=True,
        )

    # --------------------------------------------------
    # PENDING STATUS CHECK
    # --------------------------------------------------

    def test_pending_transfer_is_checked_and_remains_pending(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-001",
        )

        self.provider.get_transfer_status.return_value = {
            "provider_reference": "sandbox-reconciliation-001",
            "status": "PENDING",
        }

        result = self.reconcile(attempt)

        result.refresh_from_db()

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.PENDING,
        )

        self.provider.get_transfer_status.assert_called_once_with(
            "sandbox-reconciliation-001"
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            2,
        )

    # --------------------------------------------------
    # SUCCESSFUL STATUS CHECK
    # --------------------------------------------------

    def test_successful_provider_status_settles_reserved_funds(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-002",
        )

        self.provider.get_transfer_status.return_value = {
            "provider_reference": "sandbox-reconciliation-002",
            "status": "SUCCESSFUL",
        }

        result = self.reconcile(attempt)

        result.refresh_from_db()
        self.allocation.refresh_from_db()
        self.execution.refresh_from_db()

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.SUCCESSFUL,
        )

        self.assertEqual(
            self.execution.status,
            SplitExecution.Status.SUCCESSFUL,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            8_000_000,
        )

    # --------------------------------------------------
    # FAILED STATUS CHECK
    # --------------------------------------------------

    def test_failed_provider_status_releases_reserved_funds(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-003",
        )

        self.provider.get_transfer_status.return_value = {
            "provider_reference": "sandbox-reconciliation-003",
            "status": "FAILED",
        }

        result = self.reconcile(attempt)

        result.refresh_from_db()
        self.allocation.refresh_from_db()

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.FAILED,
        )

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.FAILED,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            10_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                payable_account.id
            ),
            0,
        )

    # --------------------------------------------------
    # UNKNOWN TRANSFER RECOVERY
    # --------------------------------------------------

    def test_unknown_without_reference_reuses_original_idempotency_key(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        self.provider.initiate_transfer.return_value = {
            "provider_reference": "sandbox-recovered-001",
            "reference": attempt.reference,
            "status": "PENDING",
            "amount_minor": 2_000_000,
            "currency": "NGN",
        }

        result = self.reconcile(attempt)

        result.refresh_from_db()

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.PENDING,
        )

        self.assertEqual(
            result.provider_reference,
            "sandbox-recovered-001",
        )

        self.provider.initiate_transfer.assert_called_once_with(
            beneficiary=self.beneficiary,
            amount_minor=2_000_000,
            reference=attempt.reference,
            idempotency_key=attempt.idempotency_key,
        )

        self.assertEqual(
            PaymentAttempt.objects.count(),
            1,
        )

    def test_unknown_without_reference_is_not_retried_without_idempotency_guarantee(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        self.provider.supports_idempotent_transfer_retries = False

        with self.assertRaises(PaymentReconciliationError):
            self.reconcile(attempt)

        self.provider.initiate_transfer.assert_not_called()

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.UNKNOWN,
        )

        self.assertIsNone(attempt.provider_reference)

    def test_recovery_with_successful_response_settles_payment(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        self.provider.initiate_transfer.return_value = {
            "provider_reference": "sandbox-recovered-002",
            "reference": attempt.reference,
            "status": "SUCCESSFUL",
            "amount_minor": 2_000_000,
            "currency": "NGN",
        }

        result = self.reconcile(attempt)

        result.refresh_from_db()
        self.allocation.refresh_from_db()

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.SUCCESSFUL,
        )

    # --------------------------------------------------
    # INVALID PROVIDER RESPONSES
    # --------------------------------------------------

    def test_mismatched_provider_reference_is_rejected(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-004",
        )

        self.provider.get_transfer_status.return_value = {
            "provider_reference": "a-different-reference",
            "status": "SUCCESSFUL",
        }

        with self.assertRaises(PaymentReconciliationError):
            self.reconcile(attempt)

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            2,
        )

    def test_mismatched_provider_amount_is_rejected(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-005",
        )

        self.provider.get_transfer_status.return_value = {
            "provider_reference": "sandbox-reconciliation-005",
            "status": "SUCCESSFUL",
            "amount_minor": 1_000_000,
        }

        with self.assertRaises(PaymentReconciliationError):
            self.reconcile(attempt)

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )

    def test_provider_status_error_does_not_change_attempt_status(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-006",
        )

        self.provider.get_transfer_status.side_effect = (
            PaymentProviderUnavailable("Provider timeout")
        )

        with self.assertRaises(PaymentReconciliationError):
            self.reconcile(attempt)

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )

    # --------------------------------------------------
    # TERMINAL ATTEMPTS
    # --------------------------------------------------

    def test_successful_attempt_is_not_checked_again(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.SUCCESSFUL,
            "sandbox-reconciliation-007",
        )

        result = self.reconcile(attempt)

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

        self.provider.get_transfer_status.assert_not_called()
        self.provider.initiate_transfer.assert_not_called()

    def test_failed_attempt_is_never_automatically_retried(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.FAILED,
            "sandbox-reconciliation-008",
        )

        result = self.reconcile(attempt)

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.FAILED,
        )

        self.provider.get_transfer_status.assert_not_called()
        self.provider.initiate_transfer.assert_not_called()

    # --------------------------------------------------
    # UNKNOWN STATUS
    # --------------------------------------------------

    def test_provider_unknown_status_keeps_payment_unsettled(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-009",
        )

        self.provider.get_transfer_status.return_value = {
            "provider_reference": "sandbox-reconciliation-009",
            "status": "UNKNOWN",
        }

        result = self.reconcile(attempt)

        result.refresh_from_db()

        self.assertEqual(
            result.status,
            PaymentAttempt.Status.UNKNOWN,
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            2,
        )

        self.allocation.refresh_from_db()

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.PENDING,
        )

    # --------------------------------------------------
    # STRICT AMOUNT VALIDATION
    # --------------------------------------------------

    def test_recovery_rejects_boolean_and_float_amounts(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        for invalid_amount in (True, 2_000_000.0):
            with self.subTest(amount=invalid_amount):
                self.provider.initiate_transfer.return_value = {
                    "provider_reference": "sandbox-invalid-amount",
                    "reference": attempt.reference,
                    "status": "PENDING",
                    "amount_minor": invalid_amount,
                    "currency": "NGN",
                }

                with self.assertRaises(PaymentReconciliationError):
                    self.reconcile(attempt)

                attempt.refresh_from_db()

                self.assertEqual(
                    attempt.status,
                    PaymentAttempt.Status.UNKNOWN,
                )

                self.assertIsNone(attempt.provider_reference)

    def test_status_check_rejects_boolean_and_float_amounts(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-strict-amount-001",
        )

        for invalid_amount in (True, 2_000_000.0):
            with self.subTest(amount=invalid_amount):
                self.provider.get_transfer_status.return_value = {
                    "provider_reference": attempt.provider_reference,
                    "status": "SUCCESSFUL",
                    "amount_minor": invalid_amount,
                }

                with self.assertRaises(PaymentReconciliationError):
                    self.reconcile(attempt)

                attempt.refresh_from_db()

                self.assertEqual(
                    attempt.status,
                    PaymentAttempt.Status.PENDING,
                )

    # --------------------------------------------------
    # PROVIDER REFERENCE NORMALIZATION
    # --------------------------------------------------

    def test_recovered_provider_reference_is_trimmed(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        self.provider.initiate_transfer.return_value = {
            "provider_reference": "  sandbox-recovered-trimmed  ",
            "reference": attempt.reference,
            "status": "PENDING",
            "amount_minor": 2_000_000,
            "currency": "NGN",
        }

        result = self.reconcile(attempt)

        self.assertEqual(
            result.provider_reference,
            "sandbox-recovered-trimmed",
        )

    # --------------------------------------------------
    # CONCURRENT RECOVERY SAFEGUARDS
    # --------------------------------------------------

    def test_recovery_does_not_overwrite_an_established_reference(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        established_reference = "already-established-reference"

        def simulate_concurrent_recovery(**kwargs):
            PaymentAttempt.objects.filter(
                id=attempt.id
            ).update(
                provider_reference=established_reference,
            )

            return {
                "provider_reference": "different-provider-reference",
                "reference": attempt.reference,
                "status": "PENDING",
                "amount_minor": 2_000_000,
                "currency": "NGN",
            }

        self.provider.initiate_transfer.side_effect = (
            simulate_concurrent_recovery
        )

        with self.assertRaises(PaymentReconciliationError):
            self.reconcile(attempt)

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.provider_reference,
            established_reference,
        )

    # --------------------------------------------------
    # PROVIDER EXCEPTION BOUNDARY
    # --------------------------------------------------

    def test_recovery_provider_error_keeps_attempt_unknown(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.UNKNOWN,
        )

        self.provider.initiate_transfer.side_effect = (
            PaymentProviderUnavailable("Provider timeout")
        )

        with self.assertRaises(PaymentReconciliationError):
            self.reconcile(attempt)

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.UNKNOWN,
        )

        self.assertIsNone(attempt.provider_reference)

    def test_unexpected_programming_error_is_not_hidden(self):
        attempt = self.create_attempt(
            PaymentAttempt.Status.PENDING,
            "sandbox-reconciliation-unexpected-error",
        )

        self.provider.get_transfer_status.side_effect = RuntimeError(
            "Unexpected internal programming error"
        )

        with self.assertRaises(RuntimeError):
            self.reconcile(attempt)

        attempt.refresh_from_db()

        self.assertEqual(
            attempt.status,
            PaymentAttempt.Status.PENDING,
        )
