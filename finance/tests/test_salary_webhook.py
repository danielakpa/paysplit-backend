import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from users.models import KYCVerification

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentWebhookEvent,
    SalaryAccount,
    SalaryDeposit,
    SplitExecution,
)

from finance.providers.sandbox import SandboxPaymentProvider


User = get_user_model()


class SalaryDepositWebhookTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="webhook@example.com",
            password="TestPassword123!",
            first_name="Webhook",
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
            name="Webhook Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="SANDBOX",
            provider_account_id="sandbox-webhook-account-001",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        self.provider = SandboxPaymentProvider()

        self.url = reverse(
            "salary-deposit-webhook",
            kwargs={"provider": "SANDBOX"},
        )

        self.payload = {
            "event_id": "webhook-event-001",
            "event_type": "salary.deposit.confirmed",
            "account_reference": "sandbox-webhook-account-001",
            "provider_reference": "sandbox-deposit-001",
            "amount_minor": 10_000_000,
            "currency": "NGN",
            "status": "SUCCESSFUL",
        }

    def create_signature(self, payload):
        raw_body = json.dumps(payload).encode("utf-8")

        signature = self.provider.generate_webhook_signature(
            raw_body
        )

        return raw_body, signature

    def send_raw_webhook(self, raw_body, signature=None):
        if signature is None:
            signature = self.provider.generate_webhook_signature(
                raw_body
            )

        return self.client.post(
            self.url,
            data=raw_body,
            content_type="application/json",
            HTTP_X_WEBHOOK_SIGNATURE=signature,
        )

    def send_webhook(self, payload=None, signature=None):
        payload = payload or self.payload

        raw_body, generated_signature = self.create_signature(
            payload
        )

        return self.send_raw_webhook(
            raw_body,
            signature or generated_signature,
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
        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_invalid_json_is_rejected(self):
        raw_body = b'{"event_id": invalid json}'

        response = self.send_raw_webhook(raw_body)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)
        self.assertEqual(SalaryDeposit.objects.count(), 0)

    # --------------------------------------------------
    # SUCCESSFUL WEBHOOK PROCESSING
    # --------------------------------------------------

    def test_valid_webhook_creates_and_processes_salary_deposit(self):
        response = self.send_webhook()

        self.assertEqual(response.status_code, 200)

        response_data = response.json()

        self.assertTrue(response_data["success"])
        self.assertFalse(response_data["duplicate"])

        self.assertEqual(SalaryDeposit.objects.count(), 1)

        deposit = SalaryDeposit.objects.get(
            provider="SANDBOX",
            provider_reference="sandbox-deposit-001",
        )

        self.assertEqual(
            deposit.status,
            SalaryDeposit.Status.CONFIRMED,
        )
        self.assertEqual(deposit.amount_minor, 10_000_000)
        self.assertIsNotNone(deposit.ledger_transaction_id)

        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertEqual(SplitExecution.objects.count(), 1)

        event = PaymentWebhookEvent.objects.get(
            provider="SANDBOX",
            event_id="webhook-event-001",
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.PROCESSED,
        )

    # --------------------------------------------------
    # DUPLICATE WEBHOOK PROTECTION
    # --------------------------------------------------

    def test_duplicate_webhook_does_not_create_duplicate_transactions(self):
        first_response = self.send_webhook()
        second_response = self.send_webhook()

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)

        self.assertTrue(second_response.json()["duplicate"])

        self.assertEqual(PaymentWebhookEvent.objects.count(), 1)
        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertEqual(SplitExecution.objects.count(), 1)

    # --------------------------------------------------
    # EVENT ID REUSE PROTECTION
    # --------------------------------------------------

    def test_reused_event_id_with_different_data_is_rejected(self):
        first_response = self.send_webhook()

        changed_payload = self.payload.copy()
        changed_payload["amount_minor"] = 20_000_000

        second_response = self.send_webhook(
            payload=changed_payload
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 400)

        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)

    # --------------------------------------------------
    # PAYLOAD VALIDATION
    # --------------------------------------------------

    def test_unsupported_currency_is_rejected(self):
        payload = self.payload.copy()
        payload["currency"] = "USD"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_unsupported_event_type_is_rejected(self):
        payload = self.payload.copy()
        payload["event_type"] = "unknown.event"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_unsupported_status_is_rejected(self):
        payload = self.payload.copy()
        payload["status"] = "PENDING"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_invalid_amounts_are_rejected(self):
        invalid_amounts = [
            0,
            -100,
            10.5,
            True,
            "10000",
            None,
        ]

        for amount in invalid_amounts:
            with self.subTest(amount=amount):
                payload = self.payload.copy()
                payload["event_id"] = f"invalid-amount-{amount}"
                payload["amount_minor"] = amount

                response = self.send_webhook(payload=payload)

                self.assertEqual(response.status_code, 400)

    # --------------------------------------------------
    # SALARY ACCOUNT VALIDATION
    # --------------------------------------------------

    def test_unknown_salary_account_is_not_processed(self):
        payload = self.payload.copy()
        payload["event_id"] = "webhook-event-unknown"
        payload["account_reference"] = "unknown-account"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(SalaryDeposit.objects.count(), 0)
        self.assertEqual(LedgerTransaction.objects.count(), 0)

        event = PaymentWebhookEvent.objects.get(
            event_id="webhook-event-unknown"
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.FAILED,
        )

    def test_inactive_salary_account_is_not_processed(self):
        self.salary_account.status = SalaryAccount.Status.SUSPENDED
        self.salary_account.save(update_fields=["status"])

        response = self.send_webhook()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(SalaryDeposit.objects.count(), 0)
        self.assertEqual(LedgerTransaction.objects.count(), 0)

    # --------------------------------------------------
    # PROVIDER REFERENCE PROTECTION
    # --------------------------------------------------

    def test_provider_reference_reused_with_different_data_is_rejected(self):
        first_response = self.send_webhook()

        changed_payload = self.payload.copy()
        changed_payload["event_id"] = "webhook-event-002"
        changed_payload["amount_minor"] = 20_000_000

        second_response = self.send_webhook(
            payload=changed_payload
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 500)

        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)

        second_event = PaymentWebhookEvent.objects.get(
            event_id="webhook-event-002"
        )

        self.assertEqual(
            second_event.status,
            PaymentWebhookEvent.Status.FAILED,
        )

    # --------------------------------------------------
    # FAILED EVENT RETRY
    # --------------------------------------------------

    def test_failed_event_can_be_retried_after_account_is_reactivated(self):
        self.salary_account.status = SalaryAccount.Status.SUSPENDED
        self.salary_account.save(update_fields=["status"])

        first_response = self.send_webhook()

        self.assertEqual(first_response.status_code, 500)

        event = PaymentWebhookEvent.objects.get(
            event_id="webhook-event-001"
        )

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.FAILED,
        )

        self.salary_account.status = SalaryAccount.Status.ACTIVE
        self.salary_account.save(update_fields=["status"])

        second_response = self.send_webhook()

        self.assertEqual(second_response.status_code, 200)
        self.assertFalse(second_response.json()["duplicate"])

        event.refresh_from_db()

        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.PROCESSED,
        )

        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertEqual(SplitExecution.objects.count(), 1)