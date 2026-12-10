
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from finance.models import (
    PaymentAttempt,
    PaymentWebhookEvent,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)


User = get_user_model()


class TransactionMonitoringAdminTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_superuser(
            email="monitoring-admin@paysplit.test",
            password="TestAdminPassword123!",
        )

        cls.customer = User.objects.create_user(
            email="monitoring-customer@paysplit.test",
            password="CustomerPassword123!",
        )

        cls.salary_account = SalaryAccount.objects.create(
            user=cls.customer,
            provider="SANDBOX",
            provider_account_id="sandbox-monitoring-001",
            account_number="1234567890",
            account_name="Monitoring Customer",
            bank_name="Test Bank",
            bank_code="001",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
        )

        cls.deposit = SalaryDeposit.objects.create(
            salary_account=cls.salary_account,
            provider="SANDBOX",
            provider_reference="SALARY-MONITOR-001",
            amount_minor=50000000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        cls.wallet = Wallet.objects.create(
            user=cls.customer,
            name="Savings",
            currency="NGN",
            status=Wallet.Status.ACTIVE,
        )

        cls.rule = SplitRule.objects.create(
            user=cls.customer,
            wallet=cls.wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=1000000,
            priority=1,
            is_active=True,
        )

        cls.execution = SplitExecution.objects.create(
            deposit=cls.deposit,
            status=SplitExecution.Status.PARTIALLY_COMPLETED,
            total_salary_minor=50000000,
            total_allocated_minor=1000000,
        )

        cls.allocation = SplitAllocation.objects.create(
            execution=cls.execution,
            rule=cls.rule,
            amount_minor=1000000,
            status=SplitAllocation.Status.FAILED,
            failure_reason="Insufficient funds at destination.",
        )

        cls.successful_attempt = PaymentAttempt.objects.create(
            allocation=cls.allocation,
            provider="SANDBOX",
            reference="PAY-MONITOR-SUCCESS-001",
            provider_reference="PROVIDER-SUCCESS-001",
            idempotency_key="IDEMPOTENCY-SUCCESS-001",
            attempt_number=1,
            amount_minor=1000000,
            currency="NGN",
            status=PaymentAttempt.Status.SUCCESSFUL,
            provider_response={
                "internal_secret": "SENSITIVE-PROVIDER-DATA",
            },
        )

        cls.failed_attempt = PaymentAttempt.objects.create(
            allocation=cls.allocation,
            provider="SANDBOX",
            reference="PAY-MONITOR-FAILED-001",
            provider_reference="PROVIDER-FAILED-001",
            idempotency_key="IDEMPOTENCY-FAILED-001",
            attempt_number=2,
            amount_minor=1000000,
            currency="NGN",
            status=PaymentAttempt.Status.FAILED,
            failure_reason="Destination account rejected the transfer.",
            provider_response={
                "internal_secret": "ANOTHER-SENSITIVE-VALUE",
            },
        )

        cls.other_provider_attempt = PaymentAttempt.objects.create(
            allocation=cls.allocation,
            provider="OTHER_PROVIDER",
            reference="PAY-MONITOR-OTHER-001",
            provider_reference="OTHER-REFERENCE-001",
            idempotency_key="IDEMPOTENCY-OTHER-001",
            attempt_number=3,
            amount_minor=1000000,
            currency="NGN",
            status=PaymentAttempt.Status.PENDING,
        )

        cls.processed_event = PaymentWebhookEvent.objects.create(
            provider="SANDBOX",
            event_id="WEBHOOK-MONITOR-001",
            event_type="transfer.successful",
            payload={
                "secret_payload": "SENSITIVE-WEBHOOK-DATA",
            },
            signature_verified=True,
            status=PaymentWebhookEvent.Status.PROCESSED,
        )

        cls.failed_event = PaymentWebhookEvent.objects.create(
            provider="SANDBOX",
            event_id="WEBHOOK-MONITOR-002",
            event_type="transfer.failed",
            payload={
                "secret_payload": "ANOTHER-SENSITIVE-WEBHOOK-VALUE",
            },
            signature_verified=False,
            status=PaymentWebhookEvent.Status.FAILED,
            processing_error="Unable to match payment reference.",
        )

    def setUp(self):
        self.client.force_login(self.admin_user)

    def get_payment_attempt_url(self, attempt):
        return reverse(
            "admin:finance_paymentattempt_change",
            args=[attempt.pk],
        )

    def get_webhook_url(self, event):
        return reverse(
            "admin:finance_paymentwebhookevent_change",
            args=[event.pk],
        )

    def get_payment_attempt_changelist(self):
        return reverse(
            "admin:finance_paymentattempt_changelist"
        )

    def get_webhook_changelist(self):
        return reverse(
            "admin:finance_paymentwebhookevent_changelist"
        )

    def test_payment_attempt_admin_page_is_accessible(self):
        response = self.client.get(
            self.get_payment_attempt_changelist()
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.successful_attempt.reference,
        )

        self.assertContains(
            response,
            self.failed_attempt.reference,
        )

    def test_payment_attempt_displays_customer_and_salary_reference(self):
        model_admin = admin.site._registry[PaymentAttempt]

        customer_email = model_admin.customer_email(
            self.successful_attempt
        )

        salary_reference = model_admin.salary_deposit_reference(
            self.successful_attempt
        )

        self.assertEqual(
            customer_email,
            self.customer.email,
        )

        self.assertEqual(
            salary_reference,
            self.deposit.provider_reference,
        )

    def test_payment_attempt_can_be_filtered_by_status(self):
        response = self.client.get(
            self.get_payment_attempt_changelist(),
            {"status__exact": "FAILED"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        result_ids = [attempt.pk for attempt in results]

        self.assertIn(
            self.failed_attempt.pk,
            result_ids,
        )

        self.assertNotIn(
            self.successful_attempt.pk,
            result_ids,
        )

        self.assertNotIn(
            self.other_provider_attempt.pk,
            result_ids,
        )

    def test_payment_attempt_can_be_filtered_by_provider(self):
        response = self.client.get(
            self.get_payment_attempt_changelist(),
            {"provider__exact": "OTHER_PROVIDER"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        result_ids = [attempt.pk for attempt in results]

        self.assertEqual(
            result_ids,
            [self.other_provider_attempt.pk],
        )

    def test_payment_attempt_can_be_searched_by_reference(self):
        response = self.client.get(
            self.get_payment_attempt_changelist(),
            {"q": "PAY-MONITOR-FAILED-001"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [attempt.pk for attempt in results],
            [self.failed_attempt.pk],
        )

    def test_payment_attempt_can_be_searched_by_customer_email(self):
        response = self.client.get(
            self.get_payment_attempt_changelist(),
            {"q": self.customer.email},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        result_ids = [attempt.pk for attempt in results]

        self.assertIn(
            self.successful_attempt.pk,
            result_ids,
        )

        self.assertIn(
            self.failed_attempt.pk,
            result_ids,
        )

    def test_failed_payment_reason_is_visible(self):
        response = self.client.get(
            self.get_payment_attempt_changelist()
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.failed_attempt.failure_reason,
        )

    def test_payment_provider_response_is_hidden(self):
        response = self.client.get(
            self.get_payment_attempt_url(
                self.failed_attempt
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            "ANOTHER-SENSITIVE-VALUE",
        )

        model_admin = admin.site._registry[PaymentAttempt]

        excluded_fields = model_admin.get_exclude(
            response.wsgi_request
        ) or ()

        self.assertIn(
            "provider_response",
            excluded_fields,
        )

    def test_webhook_event_admin_page_is_accessible(self):
        response = self.client.get(
            self.get_webhook_changelist()
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.processed_event.event_id,
        )

        self.assertContains(
            response,
            self.failed_event.event_id,
        )

    def test_webhook_events_can_be_filtered_by_status(self):
        response = self.client.get(
            self.get_webhook_changelist(),
            {"status__exact": "FAILED"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        result_ids = [event.pk for event in results]

        self.assertIn(
            self.failed_event.pk,
            result_ids,
        )

        self.assertNotIn(
            self.processed_event.pk,
            result_ids,
        )

    def test_webhook_events_can_be_searched_by_event_id(self):
        response = self.client.get(
            self.get_webhook_changelist(),
            {"q": "WEBHOOK-MONITOR-002"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [event.pk for event in results],
            [self.failed_event.pk],
        )

    def test_webhook_processing_error_is_visible(self):
        response = self.client.get(
            self.get_webhook_changelist()
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.failed_event.processing_error,
        )

    def test_webhook_payload_is_hidden(self):
        response = self.client.get(
            self.get_webhook_url(self.failed_event)
        )

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            "ANOTHER-SENSITIVE-WEBHOOK-VALUE",
        )

        model_admin = admin.site._registry[PaymentWebhookEvent]

        excluded_fields = model_admin.get_exclude(
            response.wsgi_request
        ) or ()

        self.assertIn(
            "payload",
            excluded_fields,
        )

    def test_webhook_signature_verification_status_is_visible(self):
        response = self.client.get(
            self.get_webhook_changelist()
        )

        self.assertEqual(response.status_code, 200)

        model_admin = admin.site._registry[PaymentWebhookEvent]

        self.assertIn(
            "signature_verified",
            model_admin.list_display,
        )

    def test_payment_attempts_are_read_only(self):
        from django.test import RequestFactory

        model_admin = admin.site._registry[PaymentAttempt]

        request = RequestFactory().get("/admin/")
        request.user = self.admin_user

        self.assertTrue(model_admin.has_view_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))

    def test_webhook_events_are_read_only(self):
        model_admin = admin.site._registry[PaymentWebhookEvent]

        from django.test import RequestFactory

        request = RequestFactory().get("/admin/")
        request.user = self.admin_user

        self.assertTrue(
            model_admin.has_view_permission(request)
        )

        self.assertFalse(
            model_admin.has_add_permission(request)
        )

        self.assertFalse(
            model_admin.has_change_permission(request)
        )

        self.assertFalse(
            model_admin.has_delete_permission(request)
        )
