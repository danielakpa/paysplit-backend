
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from finance.models import LedgerAccount, SalaryAccount
from finance.providers.base import PaymentProviderError
from finance.services.payment_service import (
    PaymentService,
    SalaryAccountProvisioningError,
)


User = get_user_model()


class PRDSalaryAccountProvisioningTests(TestCase):
    """
    PRD compliance tests for salary collection account provisioning.

    These tests verify that:
    1. Salary accounts are provisioned only for valid users.
    2. Only eligible pending accounts can be provisioned.
    3. The linked ledger account is valid and belongs to the user.
    4. Provider selection and responses are validated.
    5. Failed provisioning never activates an account.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="prd-salary@example.com",
            password="TestPassword123!",
            first_name="Salary",
            last_name="Tester",
            country="NG",
        )

        self.salary_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="PRD Salary Collection",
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

        self.valid_provider_response = {
            "provider_reference": "prd-salary-account-001",
            "account_number": "1234567890",
            "account_name": "Salary Tester",
            "bank_name": "PaySplit Sandbox Bank",
            "bank_code": "000000",
            "currency": "NGN",
            "status": "ACTIVE",
        }

        self.provider.create_virtual_account.return_value = (
            self.valid_provider_response.copy()
        )

    # --------------------------------------------------
    # USER VALIDATION
    # --------------------------------------------------

    def test_provisioning_rejects_missing_user(self):
        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(None)

    def test_provisioning_rejects_unsaved_user(self):
        unsaved_user = User(
            email="unsaved@example.com",
            country="NG",
        )

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(unsaved_user)

    # --------------------------------------------------
    # SALARY ACCOUNT STATUS
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_active_account_is_not_provisioned_again(
        self,
        get_provider,
    ):
        self.salary_account.provider_account_id = "existing-reference"
        self.salary_account.account_number = "1234567890"
        self.salary_account.status = SalaryAccount.Status.ACTIVE

        self.salary_account.save()

        result = PaymentService.provision_salary_account(self.user)

        self.assertEqual(
            result.status,
            SalaryAccount.Status.ACTIVE,
        )

        get_provider.assert_not_called()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_suspended_account_cannot_be_provisioned(
        self,
        get_provider,
    ):
        self.salary_account.status = SalaryAccount.Status.SUSPENDED
        self.salary_account.save()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_not_called()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_closed_account_cannot_be_provisioned(
        self,
        get_provider,
    ):
        self.salary_account.status = SalaryAccount.Status.CLOSED
        self.salary_account.save()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_not_called()

    # --------------------------------------------------
    # LEDGER ACCOUNT VALIDATION
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_account_without_linked_ledger_is_rejected(
        self,
        get_provider,
    ):
        self.salary_account.ledger_account = None
        self.salary_account.save()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_not_called()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_wrong_ledger_account_type_is_rejected(
        self,
        get_provider,
    ):
        self.salary_ledger.account_type = (
            LedgerAccount.AccountType.WALLET
        )
        self.salary_ledger.save()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_not_called()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_ledger_account_belonging_to_another_user_is_rejected(
        self,
        get_provider,
    ):
        other_user = User.objects.create_user(
            email="other-salary@example.com",
            password="TestPassword123!",
            first_name="Other",
            last_name="User",
            country="NG",
        )

        other_ledger = LedgerAccount.objects.create(
            user=other_user,
            name="Other User Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account.ledger_account = other_ledger
        self.salary_account.save()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_not_called()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_ledger_currency_must_match_salary_account_currency(
        self,
        get_provider,
    ):
        self.salary_ledger.currency = "USD"
        self.salary_ledger.save()

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_not_called()

    # --------------------------------------------------
    # PROVIDER ROUTING AND AVAILABILITY
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_unsupported_user_region_is_rejected(
        self,
        get_provider,
    ):
        get_provider.side_effect = PaymentProviderError(
            "No provider supports this region."
        )

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        get_provider.assert_called_once_with("NG")

        self.provider.create_virtual_account.assert_not_called()

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_provider_failure_does_not_activate_salary_account(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider

        self.provider.create_virtual_account.side_effect = (
            PaymentProviderError("Provider unavailable.")
        )

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

        self.assertIsNone(
            self.salary_account.provider_account_id
        )

        self.assertIsNone(
            self.salary_account.account_number
        )

    # --------------------------------------------------
    # PROVIDER RESPONSE VALIDATION
    # --------------------------------------------------

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_non_dictionary_provider_response_is_rejected(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider
        self.provider.create_virtual_account.return_value = "INVALID"

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_provider_response_missing_required_fields_is_rejected(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider

        required_fields = (
            "provider_reference",
            "account_number",
            "account_name",
            "bank_name",
            "bank_code",
            "currency",
            "status",
        )

        for missing_field in required_fields:
            with self.subTest(missing_field=missing_field):
                response = self.valid_provider_response.copy()
                response.pop(missing_field)

                self.provider.create_virtual_account.return_value = (
                    response
                )

                with self.assertRaises(
                    SalaryAccountProvisioningError
                ):
                    PaymentService.provision_salary_account(
                        self.user
                    )

                self.salary_account.refresh_from_db()

                self.assertEqual(
                    self.salary_account.status,
                    SalaryAccount.Status.PENDING,
                )

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_inactive_provider_account_is_rejected(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider

        response = self.valid_provider_response.copy()
        response["status"] = "PENDING"

        self.provider.create_virtual_account.return_value = response

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_invalid_provider_reference_is_rejected(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider

        response = self.valid_provider_response.copy()
        response["provider_reference"] = "   "

        self.provider.create_virtual_account.return_value = response

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_provider_account_currency_mismatch_is_rejected(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider

        response = self.valid_provider_response.copy()
        response["currency"] = "USD"

        self.provider.create_virtual_account.return_value = response

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )

    @patch(
        "finance.services.payment_service.PaymentProviderRouter.get_provider"
    )
    def test_provider_account_number_must_contain_only_digits(
        self,
        get_provider,
    ):
        get_provider.return_value = self.provider

        response = self.valid_provider_response.copy()
        response["account_number"] = "12345ABC"

        self.provider.create_virtual_account.return_value = response

        with self.assertRaises(SalaryAccountProvisioningError):
            PaymentService.provision_salary_account(self.user)

        self.salary_account.refresh_from_db()

        self.assertEqual(
            self.salary_account.status,
            SalaryAccount.Status.PENDING,
        )
