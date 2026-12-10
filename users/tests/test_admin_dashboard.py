from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from finance.models import (
    Beneficiary,
    PaymentAttempt,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)
from users.models import KYCVerification, User


class UserAdminDashboardTests(TestCase):

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            email="admin@paysplit.test",
            password="AdminTestPassword123!",
        )

        self.user = User.objects.create_user(
            email="customer@paysplit.test",
            password="CustomerTestPassword123!",
            first_name="Test",
            last_name="Customer",
            phone_number="08012345678",
            country="NG",
            is_email_verified=True,
            is_phone_verified=True,
        )

        self.client.force_login(self.admin_user)

    def test_dashboard_displays_user_and_salary_statistics(self):
        KYCVerification.objects.create(
            user=self.user,
            document_type="BVN",
            masked_document_number="******1234",
            provider="SANDBOX",
            status=KYCVerification.Status.APPROVED,
        )

        salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="SANDBOX",
            provider_account_id="dashboard-account-001",
            account_number="1234567890",
            account_name="Test Customer",
            bank_name="Sandbox Bank",
            status=SalaryAccount.Status.ACTIVE,
        )

        SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="SANDBOX",
            provider_reference="dashboard-confirmed-001",
            amount_minor=250000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="SANDBOX",
            provider_reference="dashboard-pending-001",
            amount_minor=100000,
            currency="NGN",
            status=SalaryDeposit.Status.PENDING,
        )

        SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="SANDBOX",
            provider_reference="dashboard-failed-001",
            amount_minor=50000,
            currency="NGN",
            status=SalaryDeposit.Status.FAILED,
        )

        response = self.client.get(
            reverse("admin:users_user_changelist")
        )

        self.assertEqual(response.status_code, 200)

        stats = response.context["dashboard_stats"]

        self.assertEqual(stats["total_users"], 2)
        self.assertEqual(stats["approved_users"], 1)
        self.assertEqual(stats["not_approved_users"], 1)

        # 250,000 kobo = NGN 2,500.00.
        self.assertEqual(
            stats["confirmed_salary_total"],
            Decimal("2500"),
        )

    def test_dashboard_displays_financial_overview_link(self):
        response = self.client.get(
            reverse("admin:users_user_changelist")
        )

        self.assertEqual(response.status_code, 200)

        expected_url = reverse(
            "admin:users_user_financial_overview",
            args=[self.user.pk],
        )

        self.assertContains(response, expected_url)
        self.assertContains(response, "View details")

    def test_financial_overview_displays_user_information(self):
        response = self.client.get(
            reverse(
                "admin:users_user_financial_overview",
                args=[self.user.pk],
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(response, self.user.email)
        self.assertContains(response, "Test")
        self.assertContains(response, "Customer")
        self.assertContains(response, "User profile")
        self.assertContains(response, "KYC verification")
        self.assertContains(response, "Salary account")

    def test_financial_overview_displays_financial_records(self):
        KYCVerification.objects.create(
            user=self.user,
            document_type="BVN",
            masked_document_number="******1234",
            provider="SANDBOX",
            status=KYCVerification.Status.APPROVED,
        )

        salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="SANDBOX",
            provider_account_id="overview-account-001",
            account_number="9876543210",
            account_name="Test Customer",
            bank_name="Sandbox Bank",
            status=SalaryAccount.Status.ACTIVE,
        )

        deposit = SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="SANDBOX",
            provider_reference="overview-deposit-001",
            amount_minor=500000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        wallet = Wallet.objects.create(
            user=self.user,
            name="Savings",
            description="Savings wallet",
        )

        beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="Test Beneficiary",
            bank_name="Test Bank",
            bank_code="001",
            account_number="1122334455",
            account_name="Beneficiary Name",
            status=Beneficiary.Status.VERIFIED,
        )

        rule = SplitRule.objects.create(
            user=self.user,
            wallet=wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
            is_active=True,
        )

        execution = SplitExecution.objects.create(
            deposit=deposit,
            status=SplitExecution.Status.SUCCESSFUL,
            total_salary_minor=500000,
            total_allocated_minor=100000,
        )

        allocation = SplitAllocation.objects.create(
            execution=execution,
            rule=rule,
            amount_minor=100000,
            status=SplitAllocation.Status.SUCCESSFUL,
        )

        PaymentAttempt.objects.create(
            allocation=allocation,
            provider="SANDBOX",
            reference="overview-payment-001",
            provider_reference="provider-payment-001",
            idempotency_key="overview-idempotency-001",
            attempt_number=1,
            amount_minor=100000,
            currency="NGN",
            status=PaymentAttempt.Status.SUCCESSFUL,
            provider_response={
                "secret_test_value": "DO_NOT_DISPLAY"
            },
        )

        response = self.client.get(
            reverse(
                "admin:users_user_financial_overview",
                args=[self.user.pk],
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(response, "Savings")
        self.assertContains(response, "Test Beneficiary")
        self.assertContains(response, "overview-deposit-001")
        self.assertContains(response, "Split execution history")
        self.assertContains(response, "Split allocation outcomes")
        self.assertContains(response, "overview-payment-001")

    def test_financial_overview_masks_sensitive_account_numbers(self):
        salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="SANDBOX",
            provider_account_id="masked-account-001",
            account_number="1234567890",
            account_name="Test Customer",
            bank_name="Sandbox Bank",
            status=SalaryAccount.Status.ACTIVE,
        )

        Beneficiary.objects.create(
            user=self.user,
            name="Masked Beneficiary",
            bank_name="Test Bank",
            bank_code="001",
            account_number="9876543210",
            account_name="Beneficiary Name",
        )

        response = self.client.get(
            reverse(
                "admin:users_user_financial_overview",
                args=[self.user.pk],
            )
        )

        self.assertEqual(response.status_code, 200)

        # The full account numbers must never appear in the HTML.
        self.assertNotContains(response, "1234567890")
        self.assertNotContains(response, "9876543210")

        # Only the final four digits should be visible.
        self.assertContains(response, "••••7890")
        self.assertContains(response, "••••3210")

    def test_financial_overview_does_not_display_provider_response(self):
        salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="SANDBOX",
            provider_account_id="sensitive-account-001",
            account_number="1234509876",
        )

        deposit = SalaryDeposit.objects.create(
            salary_account=salary_account,
            provider="SANDBOX",
            provider_reference="sensitive-deposit-001",
            amount_minor=100000,
            status=SalaryDeposit.Status.CONFIRMED,
        )

        wallet = Wallet.objects.create(
            user=self.user,
            name="Sensitive Test Wallet",
        )

        rule = SplitRule.objects.create(
            user=self.user,
            wallet=wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=10000,
            priority=1,
        )

        execution = SplitExecution.objects.create(
            deposit=deposit,
            total_salary_minor=100000,
        )

        allocation = SplitAllocation.objects.create(
            execution=execution,
            rule=rule,
            amount_minor=10000,
        )

        PaymentAttempt.objects.create(
            allocation=allocation,
            provider="SANDBOX",
            reference="sensitive-payment-001",
            idempotency_key="sensitive-idempotency-001",
            amount_minor=10000,
            provider_response={
                "secret_test_value": "DO_NOT_DISPLAY"
            },
        )

        response = self.client.get(
            reverse(
                "admin:users_user_financial_overview",
                args=[self.user.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "DO_NOT_DISPLAY")

    def test_financial_overview_returns_404_for_unknown_user(self):
        response = self.client.get(
            reverse(
                "admin:users_user_financial_overview",
                args=[999999],
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_non_staff_user_cannot_access_financial_overview(self):
        customer = User.objects.create_user(
            email="another-customer@paysplit.test",
            password="CustomerPassword123!",
        )

        self.client.force_login(customer)

        response = self.client.get(
            reverse(
                "admin:users_user_financial_overview",
                args=[self.user.pk],
            )
        )

        self.assertEqual(response.status_code, 302)