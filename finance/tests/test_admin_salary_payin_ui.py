import re
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    SalaryAccount,
    SalaryDeposit,
    SplitExecution,
)
from users.models import KYCVerification


User = get_user_model()


class AdminSandboxSalaryPayInUITests(TestCase):

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            email="admin-ui@example.com",
            password="TestAdminPassword123!",
        )

        self.customer = User.objects.create_user(
            email="customer-ui@example.com",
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
            name="Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account = SalaryAccount.objects.create(
            user=self.customer,
            provider="SANDBOX",
            provider_account_id="sandbox-admin-ui-account",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        self.url = reverse(
            "admin:finance_salaryaccount_sandbox_payin",
            args=[self.salary_account.pk],
        )

        self.client.force_login(self.admin_user)

    def preview(self, amount="150000.00"):
        return self.client.post(
            self.url,
            {
                "action": "preview",
                "amount": amount,
            },
        )

    def test_admin_can_open_sandbox_payin_page(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.customer.email)
        self.assertContains(response, "Initiate sandbox salary pay-in")

    def test_admin_can_preview_payin_amount(self):
        response = self.preview()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Review sandbox pay-in")
        self.assertContains(response, "150,000.00")
        self.assertIn("confirmation_token", response.context)

    def test_admin_can_confirm_payin(self):
        preview_response = self.preview()

        token = preview_response.context["confirmation_token"]

        response = self.client.post(
            self.url,
            {
                "action": "confirm",
                "confirmation_token": token,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "processed successfully")
        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(SplitExecution.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)

        deposit = SalaryDeposit.objects.get()
        self.assertEqual(deposit.amount_minor, 15_000_000)
        self.assertEqual(deposit.status, SalaryDeposit.Status.CONFIRMED)

    def test_repeated_confirmation_does_not_duplicate_deposit(self):
        preview_response = self.preview()
        token = preview_response.context["confirmation_token"]

        first_response = self.client.post(
            self.url,
            {
                "action": "confirm",
                "confirmation_token": token,
            },
        )

        second_response = self.client.post(
            self.url,
            {
                "action": "confirm",
                "confirmation_token": token,
            },
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(SalaryDeposit.objects.count(), 1)
        self.assertEqual(LedgerTransaction.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertEqual(SplitExecution.objects.count(), 1)

    def test_invalid_amount_does_not_create_deposit(self):
        response = self.preview(amount="0")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(SalaryDeposit.objects.count(), 0)
        self.assertContains(response, "Ensure this value is greater than or equal to 0.01")

    def test_invalid_confirmation_token_is_rejected(self):
        response = self.client.post(
            self.url,
            {
                "action": "confirm",
                "confirmation_token": "invalid-token",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_confirmation_token_cannot_be_used_by_another_admin(self):
        preview_response = self.preview()
        token = preview_response.context["confirmation_token"]

        another_admin = User.objects.create_superuser(
            email="another-admin@example.com",
            password="AnotherAdminPassword123!",
        )
        self.client.force_login(another_admin)

        response = self.client.post(
            self.url,
            {
                "action": "confirm",
                "confirmation_token": token,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_staff_without_payin_permission_is_denied(self):
        staff_user = User.objects.create_user(
            email="restricted-staff@example.com",
            password="RestrictedPassword123!",
            is_staff=True,
            country="NG",
        )
        self.client.force_login(staff_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(SalaryDeposit.objects.count(), 0)

    def test_non_sandbox_account_has_no_payin_link(self):
        self.salary_account.provider = "OTHER"
        self.salary_account.save(update_fields=["provider"])

        changelist_url = reverse("admin:finance_salaryaccount_changelist")
        response = self.client.get(changelist_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not available")
        self.assertNotContains(
            response,
            f"/{self.salary_account.pk}/sandbox-pay-in/",
        )
    def test_financial_records_remain_read_only(self):
        changelist_url = reverse("admin:finance_salarydeposit_changelist")
        response = self.client.get(changelist_url)

        self.assertEqual(response.status_code, 200)

        add_url = reverse("admin:finance_salarydeposit_add")
        add_response = self.client.get(add_url)

        self.assertEqual(add_response.status_code, 403)