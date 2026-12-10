import os
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from finance.models import (
    LedgerAccount,
    SalaryAccount,
)
from finance.providers.base import PaymentProviderResponseError
from finance.providers.sandbox import SandboxPaymentProvider
from finance.services.payment_service import (
    PaymentService,
    SalaryAccountProvisioningError,
)


User = get_user_model()


class VirtualAccountProvisioningTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="payment@example.com",
            password="TestPassword123!",
            first_name="Payment",
            last_name="Tester",
            country="NG",
        )

        self.salary_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Test Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="SANDBOX",
            currency="NGN",
            status=SalaryAccount.Status.PENDING,
            ledger_account=self.salary_ledger,
        )

        self.provider = Mock()
        self.provider.provider_name = "SANDBOX"
        self.provider.supports_idempotent_account_provisioning = True

        self.provider.create_virtual_account.return_value = {
            "provider_reference": "sandbox-account-123",
            "account_number": "1234567890",
            "account_name": "Payment Tester",
            "bank_name": "PaySplit Sandbox Bank",
            "bank_code": "000000",
            "currency": "NGN",
            "status": "ACTIVE",
        }

        self.expected_idempotency_key = (
            f"salary-account-provisioning-{self.salary_account.pk}"
        )

    # --------------------------------------------------
    # SUCCESSFUL PROVISIONING
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_salary_account_is_provisioned_successfully(
        self, get_provider
    ):
        get_provider.return_value = self.provider

        result = PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(result.pk, self.salary_account.pk)
        self.assertEqual(
            self.salary_account.provider_account_id,
            "sandbox-account-123",
        )
        self.assertEqual(
            self.salary_account.account_number,
            "1234567890",
        )
        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.ACTIVE,
        )

        self.provider.create_virtual_account.assert_called_once_with(
            user=self.user,
            salary_account=self.salary_account,
            idempotency_key=self.expected_idempotency_key,
        )

    # --------------------------------------------------
    # IDEMPOTENCY
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_repeated_provisioning_does_not_call_provider_again(
        self, get_provider
    ):
        get_provider.return_value = self.provider

        PaymentService.provision_salary_account(self.user)

        first_result = PaymentService.provision_salary_account(
            self.user
        )

        self.assertEqual(
            first_result.status,
            SalaryAccount.Status.ACTIVE,
        )

        self.provider.create_virtual_account.assert_called_once()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_retry_uses_the_same_idempotency_key(
        self, get_provider
    ):
        get_provider.return_value = self.provider

        self.provider.create_virtual_account.side_effect = [
            PaymentProviderResponseError("Temporary provider failure"),
            {
                "provider_reference": "sandbox-account-123",
                "account_number": "1234567890",
                "account_name": "Payment Tester",
                "bank_name": "PaySplit Sandbox Bank",
                "bank_code": "000000",
                "currency": "NGN",
                "status": "ACTIVE",
            },
        ]

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        result = PaymentService.provision_salary_account(self.user)

        self.assertEqual(
            result.status,
            SalaryAccount.Status.ACTIVE,
        )

        self.assertEqual(
            self.provider.create_virtual_account.call_count,
            2,
        )

        first_call = (
            self.provider.create_virtual_account.call_args_list[0]
        )
        second_call = (
            self.provider.create_virtual_account.call_args_list[1]
        )

        self.assertEqual(
            first_call.kwargs["idempotency_key"],
            self.expected_idempotency_key,
        )

        self.assertEqual(
            second_call.kwargs["idempotency_key"],
            self.expected_idempotency_key,
        )

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_provider_without_idempotency_support_is_rejected(
        self, get_provider
    ):
        self.provider.supports_idempotent_account_provisioning = False
        get_provider.return_value = self.provider

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.provider.create_virtual_account.assert_not_called()

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    # --------------------------------------------------
    # SANDBOX IDEMPOTENCY
    # --------------------------------------------------

    @patch.dict(
        os.environ,
        {"PAYMENT_SANDBOX_WEBHOOK_SECRET": "test-webhook-secret"},
    )
    def test_sandbox_returns_same_account_for_same_key(self):

        provider = SandboxPaymentProvider()

        idempotency_key = (
            f"salary-account-provisioning-{self.salary_account.pk}"
        )

        first_result = provider.create_virtual_account(
            user=self.user,
            salary_account=self.salary_account,
            idempotency_key=idempotency_key,
        )

        second_result = provider.create_virtual_account(
            user=self.user,
            salary_account=self.salary_account,
            idempotency_key=idempotency_key,
        )

        self.assertEqual(first_result, second_result)

    # --------------------------------------------------
    # MISSING SALARY ACCOUNT
    # --------------------------------------------------

    def test_missing_salary_account_is_rejected(self):
        self.salary_account.delete()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

    # --------------------------------------------------
    # INVALID PROVIDER RESPONSE
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_missing_provider_reference_is_rejected(
        self, get_provider
    ):
        get_provider.return_value = self.provider

        self.provider.create_virtual_account.return_value = {
            "account_number": "1234567890",
            "account_name": "Payment Tester",
            "bank_name": "PaySplit Sandbox Bank",
            "bank_code": "000000",
            "currency": "NGN",
            "status": "ACTIVE",
        }

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    # --------------------------------------------------
    # CURRENCY VALIDATION
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_currency_mismatch_is_rejected(self, get_provider):
        get_provider.return_value = self.provider

        self.provider.create_virtual_account.return_value[
            "currency"
        ] = "USD"

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    # --------------------------------------------------
    # INVALID ACCOUNT NUMBER
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_invalid_account_number_is_rejected(
        self, get_provider
    ):
        get_provider.return_value = self.provider

        self.provider.create_virtual_account.return_value[
            "account_number"
        ] = "INVALID123"

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    # --------------------------------------------------
    # PROVIDER ROUTING
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_provider_is_selected_using_user_country(
        self, get_provider
    ):
        get_provider.return_value = self.provider

        PaymentService.provision_salary_account(self.user)

        get_provider.assert_called_once_with("NG")