
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse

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
    Wallet,
)
from users.models import KYCVerification, PhoneVerification


User = get_user_model()


FINANCE_ADMIN_MODELS = (
    SalaryAccount,
    Wallet,
    Beneficiary,
    SplitRule,
    SalaryDeposit,
    LedgerAccount,
    LedgerTransaction,
    LedgerEntry,
    SplitExecution,
    SplitAllocation,
    PaymentAttempt,
    PaymentWebhookEvent,
)

USER_ADMIN_MODELS = (
    User,
    KYCVerification,
    PhoneVerification,
)


class AdministrationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_superuser(
            email="admin@paysplit.test",
            password="TestAdminPassword123!",
        )

    def setUp(self):
        self.client.force_login(self.admin_user)
        self.request = RequestFactory().get("/admin/")
        self.request.user = self.admin_user

    def test_all_finance_models_are_registered(self):
        for model in FINANCE_ADMIN_MODELS:
            with self.subTest(model=model.__name__):
                self.assertIn(model, admin.site._registry)

    def test_all_user_models_are_registered(self):
        for model in USER_ADMIN_MODELS:
            with self.subTest(model=model.__name__):
                self.assertIn(model, admin.site._registry)

    def test_finance_admin_pages_are_accessible(self):
        for model in FINANCE_ADMIN_MODELS:
            with self.subTest(model=model.__name__):
                url = reverse(
                    f"admin:{model._meta.app_label}_"
                    f"{model._meta.model_name}_changelist"
                )
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_user_admin_pages_are_accessible(self):
        for model in USER_ADMIN_MODELS:
            with self.subTest(model=model.__name__):
                url = reverse(
                    f"admin:{model._meta.app_label}_"
                    f"{model._meta.model_name}_changelist"
                )
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_financial_records_are_read_only(self):
        for model in FINANCE_ADMIN_MODELS:
            with self.subTest(model=model.__name__):
                model_admin = admin.site._registry[model]

                self.assertTrue(
                    model_admin.has_view_permission(self.request)
                )
                self.assertFalse(
                    model_admin.has_add_permission(self.request)
                )
                self.assertFalse(
                    model_admin.has_change_permission(self.request)
                )
                self.assertFalse(
                    model_admin.has_delete_permission(self.request)
                )

    def test_user_records_are_read_only(self):
        for model in USER_ADMIN_MODELS:
            with self.subTest(model=model.__name__):
                model_admin = admin.site._registry[model]

                self.assertTrue(
                    model_admin.has_view_permission(self.request)
                )
                self.assertFalse(
                    model_admin.has_add_permission(self.request)
                )
                self.assertFalse(
                    model_admin.has_change_permission(self.request)
                )
                self.assertFalse(
                    model_admin.has_delete_permission(self.request)
                )

    def test_sensitive_fields_are_excluded_from_admin_forms(self):
        sensitive_fields = {
            SalaryAccount: "account_number",
            Beneficiary: "account_number",
            PaymentAttempt: "provider_response",
            PaymentWebhookEvent: "payload",
            PhoneVerification: "otp_hash",
            User: "password",
        }

        for model, sensitive_field in sensitive_fields.items():
            with self.subTest(model=model.__name__):
                model_admin = admin.site._registry[model]

                excluded_fields = model_admin.get_exclude(
                    self.request
                ) or ()

                self.assertIn(
                    sensitive_field,
                    excluded_fields,
                )

                readonly_fields = model_admin.get_readonly_fields(
                    self.request
                )

                self.assertNotIn(
                    sensitive_field,
                    readonly_fields,
                )

    def test_beneficiary_account_number_is_masked(self):
        user = User.objects.create_user(
            email="customer@paysplit.test",
            password="CustomerPassword123!",
        )

        beneficiary = Beneficiary.objects.create(
            user=user,
            name="Test Beneficiary",
            bank_name="Test Bank",
            bank_code="001",
            account_number="0123456789",
        )

        model_admin = admin.site._registry[Beneficiary]

        masked_value = model_admin.masked_account_number(
            beneficiary
        )

        self.assertEqual(masked_value, "••••6789")
        self.assertNotEqual(
            masked_value,
            beneficiary.account_number,
        )

    def test_salary_account_number_is_masked(self):
        user = User.objects.create_user(
            email="salary@paysplit.test",
            password="CustomerPassword123!",
        )

        salary_account = SalaryAccount.objects.create(
            user=user,
            provider="SANDBOX",
            provider_account_id="sandbox-account-001",
            account_number="1234567890",
            account_name="Test Customer",
            bank_name="Sandbox Bank",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
        )

        model_admin = admin.site._registry[SalaryAccount]

        masked_value = model_admin.masked_account_number(
            salary_account
        )

        self.assertEqual(masked_value, "••••7890")
        self.assertNotEqual(
            masked_value,
            salary_account.account_number,
        )

    def test_salary_account_number_is_not_searchable(self):
        model_admin = admin.site._registry[SalaryAccount]

        self.assertNotIn(
            "account_number",
            model_admin.search_fields,
        )

    def test_salary_account_detail_page_hides_full_account_number(self):
        user = User.objects.create_user(
            email="salarydetail@paysplit.test",
            password="CustomerPassword123!",
        )

        salary_account = SalaryAccount.objects.create(
            user=user,
            provider="SANDBOX",
            provider_account_id="sandbox-account-detail-001",
            account_number="9876543210",
            account_name="Sensitive Salary Customer",
            bank_name="Sandbox Bank",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
        )

        url = reverse(
            "admin:finance_salaryaccount_change",
            args=[salary_account.pk],
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            salary_account.account_number,
        )

        self.assertContains(
            response,
            "••••3210",
        )

    def test_sensitive_fields_do_not_appear_on_admin_detail_pages(self):
        user = User.objects.create_user(
            email="sensitive@paysplit.test",
            password="CustomerPassword123!",
        )

        beneficiary = Beneficiary.objects.create(
            user=user,
            name="Sensitive Beneficiary",
            bank_name="Test Bank",
            bank_code="001",
            account_number="9876543210",
        )

        phone_verification = PhoneVerification.objects.create(
            user=user,
            phone_number="+2348012345678",
            otp_hash="sensitive-otp-hash-value",
            expires_at="2030-01-01T00:00:00Z",
        )

        beneficiary_url = reverse(
            "admin:finance_beneficiary_change",
            args=[beneficiary.pk],
        )
        phone_url = reverse(
            "admin:users_phoneverification_change",
            args=[phone_verification.pk],
        )

        beneficiary_response = self.client.get(beneficiary_url)
        phone_response = self.client.get(phone_url)

        self.assertEqual(beneficiary_response.status_code, 200)
        self.assertEqual(phone_response.status_code, 200)

        self.assertNotContains(
            beneficiary_response,
            beneficiary.account_number,
        )
        self.assertNotContains(
            phone_response,
            phone_verification.otp_hash,
        )

    def test_anonymous_users_cannot_access_admin(self):
        self.client.logout()

        response = self.client.get(
            reverse("admin:index")
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn(
            reverse("admin:login"),
            response.url,
        )
