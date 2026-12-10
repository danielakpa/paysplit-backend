import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentWebhookEvent,
    SalaryAccount,
    SalaryDeposit,
    SplitExecution,
)
from finance.services.sandbox_salary_payin import (
    SandboxSalaryPayInError,
    SandboxSalaryPayInService,
)
from users.models import KYCVerification


User = get_user_model()


class AdminSandboxSalaryPayInTests(TestCase):

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            email="payin-admin@example.com",
            password="TestAdminPassword123!",
        )

        self.customer = User.objects.create_user(
            email="payin-customer@example.com",
            password="TestCustomerPassword123!",
            first_name="Test",
            last_name="Customer",
            country="NG",
        )

        KYCVerification.objects.create(
            user=self.customer,
            document_type=KYCVerification.DocumentType.BVN,
            masked_document_number="*******1234",
            provider="TEST_PROVIDER",
            status=KYCVerification.Status.APPROVED,
        )

        self.salary_ledger = LedgerAccount.objects.create(
            user=self.customer,
            name="Sandbox Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account = SalaryAccount.objects.create(
            user=self.customer,
            provider="SANDBOX",
            provider_account_id="sandbox-admin-account-001",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        self.request_id = uuid.uuid4()
        self.amount_minor = 10_000_000

    def initiate(self, **overrides):
        arguments = {
            "salary_account_id": self.salary_account.pk,
            "amount_minor": self.amount_minor,
            "initiated_by": self.admin_user,
            "request_id": self.request_id,
        }
        arguments.update(overrides)

        return SandboxSalaryPayInService.initiate(**arguments)

    def test_admin_can_initiate_sandbox_salary_payin(self):
        result = self.initiate()

        self.assertTrue(result["success"])
        self.assertFalse(result["duplicate"])

        deposit = SalaryDeposit.objects.get(
            pk=result["deposit_id"]
        )

        self.assertEqual(
            deposit.status,
            SalaryDeposit.Status.CONFIRMED,
        )
        self.assertEqual(deposit.amount_minor, self.amount_minor)
        self.assertEqual(deposit.currency, "NGN")
        self.assertEqual(deposit.provider, "SANDBOX")
        self.assertIsNotNone(deposit.ledger_transaction_id)

        self.assertEqual(SplitExecution.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)

        event = PaymentWebhookEvent.objects.get(
            event_id=f"admin-sandbox-salary-{self.request_id.hex}"
        )
        self.assertEqual(
            event.status,
            PaymentWebhookEvent.Status.PROCESSED,
        )
        self.assertTrue(event.signature_verified)

    def test_repeated_request_does_not_credit_salary_twice(self):
        first = self.initiate()
        second = self.initiate()

        self.assertTrue(first["success"])
        self.assertTrue(second["success"])
        self.assertTrue(second["duplicate"])

        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertEqual(SplitExecution.objects.count(), 1)

    def test_same_request_id_with_different_amount_is_rejected(self):
        self.initiate()

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate(amount_minor=20_000_000)

        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)

    def test_non_positive_amount_is_rejected(self):
        for amount in (0, -1, 1.5, True, "1000", None):
            with self.subTest(amount=amount):
                with self.assertRaises(SandboxSalaryPayInError):
                    self.initiate(amount_minor=amount)

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_invalid_request_id_is_rejected(self):
        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate(request_id="not-a-uuid")

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_inactive_salary_account_is_rejected(self):
        self.salary_account.status = SalaryAccount.Status.SUSPENDED
        self.salary_account.save(update_fields=["status"])

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate()

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_unapproved_kyc_is_rejected(self):
        KYCVerification.objects.filter(
            user=self.customer
        ).update(status=KYCVerification.Status.PENDING)

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate()

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_missing_salary_ledger_is_rejected(self):
        self.salary_account.ledger_account = None
        self.salary_account.save(update_fields=["ledger_account"])

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate()

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_non_sandbox_provider_is_rejected(self):
        self.salary_account.provider = "OTHER"
        self.salary_account.save(update_fields=["provider"])

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate()

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_non_nigerian_customer_is_rejected(self):
        self.customer.country = "US"
        self.customer.save(update_fields=["country"])

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate()

        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_unauthorized_user_is_rejected(self):
        ordinary_user = User.objects.create_user(
            email="ordinary@example.com",
            password="OrdinaryPassword123!",
            country="NG",
        )

        with self.assertRaises(SandboxSalaryPayInError):
            self.initiate(initiated_by=ordinary_user)

        self.assertEqual(SalaryDeposit.objects.count(), 0)