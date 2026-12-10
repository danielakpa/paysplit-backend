
import json
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse

from users.models import KYCVerification

from finance.models import (
    Beneficiary,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentAttempt,
    PaymentWebhookEvent,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
)

from finance.providers.sandbox import SandboxPaymentProvider

from finance.services.execution import FinancialExecutionService
from finance.services.beneficiary_payment import (
    BeneficiaryPaymentError,
    BeneficiaryPaymentService,
)


User = get_user_model()


class BeneficiaryTransferWebhookTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="beneficiary-webhook@example.com",
            password="TestPassword123!",
            first_name="Webhook",
            last_name="Beneficiary",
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
            name="Webhook Salary Collection",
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
            provider_reference="WEBHOOK-SALARY-001",
            amount_minor=10_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        self.beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="Webhook Test Beneficiary",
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

        self.mock_provider = Mock()
        self.mock_provider.provider_name = "SANDBOX"
        self.mock_provider.initiate_transfer.return_value = {
            "provider_reference": "sandbox-webhook-transfer-001",
            "status": "PENDING",
            "amount_minor": 2_000_000,
            "currency": "NGN",
        }

        self.signing_provider = SandboxPaymentProvider()

        self.url = reverse(
            "beneficiary-transfer-webhook",
            kwargs={"provider": "SANDBOX"},
        )

        self.attempt = self.create_payment_attempt()

        self.payload = {
            "event_id": "beneficiary-webhook-event-001",
            "event_type": "beneficiary.transfer.updated",
            "provider_reference": "sandbox-webhook-transfer-001",
            "amount_minor": 2_000_000,
            "currency": "NGN",
            "status": "SUCCESSFUL",
        }

    # --------------------------------------------------
    # HELPERS
    # --------------------------------------------------

    def create_payment_attempt(self):
        with patch(
            "finance.services.beneficiary_payment."
            "PaymentProviderRouter.get_provider_by_name"
        ) as get_provider:

            get_provider.return_value = self.mock_provider

            return (
                BeneficiaryPaymentService.initiate_beneficiary_payment(
                    self.allocation.id,
                    self.user,
                )
            )

    def create_signature(self, payload):
        raw_body = json.dumps(payload).encode("utf-8")

        signature = (
            self.signing_provider.generate_webhook_signature(
                raw_body
            )
        )

        return raw_body, signature

    def send_raw_webhook(self, raw_body, signature=None):
        if signature is None:
            signature = (
                self.signing_provider.generate_webhook_signature(
                    raw_body
                )
            )

        return self.client.post(
            self.url,
            data=raw_body,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE=signature,
        )

    def send_webhook(self, payload=None, signature=None):
        if payload is None:
            payload = self.payload

        raw_body, generated_signature = self.create_signature(
            payload
        )

        return self.send_raw_webhook(
            raw_body,
            signature or generated_signature,
        )

    def get_system_account(self, account_type):
        return LedgerAccount.objects.get(
            account_type=account_type,
            currency="NGN",
            is_system=True,
        )

    # --------------------------------------------------
    # SIGNATURE VALIDATION
    # --------------------------------------------------

    def test_invalid_signature_is_rejected(self):
        response = self.send_webhook(
            signature="invalid-signature"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

        self.attempt.refresh_from_db()

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.PENDING,
        )

    # --------------------------------------------------
    # RAW REQUEST VALIDATION
    # --------------------------------------------------

    def test_invalid_json_is_rejected(self):
        response = self.send_raw_webhook(b"{invalid-json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_non_object_json_payload_is_rejected(self):
        raw_body = json.dumps(["not", "an", "object"]).encode()

        response = self.send_raw_webhook(raw_body)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_empty_request_body_is_rejected(self):
        response = self.send_raw_webhook(b"")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_missing_required_field_is_rejected(self):
        payload = self.payload.copy()
        del payload["provider_reference"]

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    # --------------------------------------------------
    # SUCCESSFUL TRANSFER
    # --------------------------------------------------

    def test_successful_webhook_settles_beneficiary_payment(self):
        response = self.send_webhook()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertFalse(response.json()["duplicate"])

        self.attempt.refresh_from_db()
        self.allocation.refresh_from_db()
        self.execution.refresh_from_db()

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

        self.assertIsNotNone(self.attempt.completed_at)

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.SUCCESSFUL,
        )

        self.assertEqual(
            self.execution.status,
            SplitExecution.Status.SUCCESSFUL,
        )

        self.assertEqual(
            self.salary_ledger.entries.aggregate(
                total=Sum("amount_minor")
            )["total"],
            12_000_000,
        )

        self.assertEqual(payable_account.currency, "NGN")

        self.assertEqual(
            FinancialExecutionService.get_system_account(
                LedgerAccount.AccountType.EXTERNAL_CLEARING,
                "NGN",
            ).currency,
            "NGN",
        )

        event = PaymentWebhookEvent.objects.get(
            event_id=self.payload["event_id"]
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.PROCESSED,
        )

    # --------------------------------------------------
    # FAILED TRANSFER
    # --------------------------------------------------

    def test_failed_webhook_releases_reserved_funds(self):
        payload = self.payload.copy()
        payload["status"] = "FAILED"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 200)

        self.attempt.refresh_from_db()
        self.allocation.refresh_from_db()
        self.execution.refresh_from_db()

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.FAILED,
        )

        self.assertIsNotNone(self.attempt.completed_at)

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.FAILED,
        )

        self.assertEqual(
            self.execution.status,
            SplitExecution.Status.FAILED,
        )

        from finance.services.ledger import LedgerService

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
    # PENDING TRANSFER
    # --------------------------------------------------

    def test_pending_webhook_keeps_payment_pending(self):
        payload = self.payload.copy()
        payload["status"] = "PENDING"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 200)

        self.attempt.refresh_from_db()
        self.allocation.refresh_from_db()

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.PENDING,
        )

        self.assertEqual(
            self.allocation.status,
            SplitAllocation.Status.PENDING,
        )

    # --------------------------------------------------
    # DUPLICATE WEBHOOK PROTECTION
    # --------------------------------------------------

    def test_duplicate_success_webhook_does_not_duplicate_ledger_entries(self):
        first_response = self.send_webhook()

        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        second_response = self.send_webhook()

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)

        self.assertTrue(second_response.json()["duplicate"])

        self.assertEqual(PaymentWebhookEvent.objects.count(), 1)

        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )

    def test_different_event_ids_do_not_duplicate_transfer_settlement(self):
        first_response = self.send_webhook()

        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        second_payload = self.payload.copy()
        second_payload["event_id"] = "beneficiary-webhook-event-002"

        second_response = self.send_webhook(
            payload=second_payload
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)

        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )

        self.attempt.refresh_from_db()

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

    # --------------------------------------------------
    # EVENT ID REUSE PROTECTION
    # --------------------------------------------------

    def test_reused_event_id_with_different_data_is_rejected(self):
        first_response = self.send_webhook()

        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        changed_payload = self.payload.copy()
        changed_payload["amount_minor"] = 3_000_000

        second_response = self.send_webhook(
            payload=changed_payload
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 400)

        self.assertEqual(PaymentWebhookEvent.objects.count(), 1)

        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )

    # --------------------------------------------------
    # PROVIDER REFERENCE VALIDATION
    # --------------------------------------------------

    def test_unknown_provider_reference_is_not_settled(self):
        payload = self.payload.copy()
        payload["event_id"] = "unknown-transfer-event"
        payload["provider_reference"] = "unknown-provider-reference"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 500)

        self.attempt.refresh_from_db()

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.PENDING,
        )

        event = PaymentWebhookEvent.objects.get(
            event_id="unknown-transfer-event"
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.FAILED,
        )

    def test_provider_reference_with_wrong_amount_is_not_settled(self):
        transaction_count = LedgerTransaction.objects.count()
        entry_count = LedgerEntry.objects.count()

        payload = self.payload.copy()
        payload["event_id"] = "wrong-transfer-amount-event"
        payload["amount_minor"] = 3_000_000

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 500)

        self.attempt.refresh_from_db()

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.PENDING,
        )

        event = PaymentWebhookEvent.objects.get(
            event_id="wrong-transfer-amount-event"
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.FAILED,
        )

        # Invalid transfer data must not create ledger postings.
        self.assertEqual(
            LedgerTransaction.objects.count(),
            transaction_count,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            entry_count,
        )

    # --------------------------------------------------
    # FAILED EVENT RECOVERY
    # --------------------------------------------------

    def test_failed_event_can_be_retried_after_temporary_error(self):
        service_path = (
            "finance.services.beneficiary_webhook."
            "BeneficiaryPaymentService.process_transfer_update"
        )

        with patch(
            service_path,
            side_effect=BeneficiaryPaymentError(
                "Temporary processing failure"
            ),
        ):
            first_response = self.send_webhook()

        self.assertEqual(first_response.status_code, 500)

        event = PaymentWebhookEvent.objects.get(
            event_id=self.payload["event_id"]
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.FAILED,
        )

        second_response = self.send_webhook()

        self.assertEqual(second_response.status_code, 200)

        event.refresh_from_db()
        self.attempt.refresh_from_db()

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.PROCESSED,
        )

        self.assertEqual(
            self.attempt.status,
            PaymentAttempt.Status.SUCCESSFUL,
        )

    # --------------------------------------------------
    # PAYLOAD VALIDATION
    # --------------------------------------------------

    def test_unsupported_currency_is_rejected(self):
        payload = self.payload.copy()
        payload["currency"] = "USD"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_unsupported_status_is_rejected(self):
        payload = self.payload.copy()
        payload["status"] = "CANCELLED"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_unsupported_event_type_is_rejected(self):
        payload = self.payload.copy()
        payload["event_type"] = "salary.deposit.confirmed"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_amount_must_be_a_positive_integer(self):
        invalid_amounts = [
            0,
            -1,
            2.5,
            True,
            False,
            "2000000",
            None,
        ]

        for index, amount in enumerate(invalid_amounts):
            with self.subTest(amount=amount):
                payload = self.payload.copy()
                payload["event_id"] = f"invalid-amount-event-{index}"
                payload["amount_minor"] = amount

                response = self.send_webhook(payload=payload)

                self.assertEqual(response.status_code, 400)

        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)
