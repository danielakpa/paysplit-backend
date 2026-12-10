
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)


User = get_user_model()


FINANCIAL_MONITORING_MODELS = (
    SalaryDeposit,
    LedgerAccount,
    LedgerTransaction,
    LedgerEntry,
    SplitExecution,
    SplitAllocation,
)


class FinancialMonitoringAdminTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_superuser(
            email="financial-admin@paysplit.test",
            password="TestAdminPassword123!",
        )

        cls.customer = User.objects.create_user(
            email="financial-customer@paysplit.test",
            password="CustomerPassword123!",
        )

        cls.salary_ledger = LedgerAccount.objects.create(
            user=cls.customer,
            name="Customer Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        cls.wallet_ledger = LedgerAccount.objects.create(
            user=cls.customer,
            name="Customer Savings Wallet",
            account_type=LedgerAccount.AccountType.WALLET,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        cls.salary_account = SalaryAccount.objects.create(
            user=cls.customer,
            provider="SANDBOX",
            provider_account_id="financial-monitoring-account-001",
            account_number="1234567890",
            account_name="Financial Monitoring Customer",
            bank_name="Test Bank",
            bank_code="001",
            currency="NGN",
            ledger_account=cls.salary_ledger,
            status=SalaryAccount.Status.ACTIVE,
        )

        cls.deposit = SalaryDeposit.objects.create(
            salary_account=cls.salary_account,
            provider="SANDBOX",
            provider_reference="FINANCIAL-SALARY-001",
            amount_minor=50000000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

        cls.failed_deposit = SalaryDeposit.objects.create(
            salary_account=cls.salary_account,
            provider="SANDBOX",
            provider_reference="FINANCIAL-SALARY-002",
            amount_minor=20000000,
            currency="NGN",
            status=SalaryDeposit.Status.FAILED,
        )

        cls.other_provider_deposit = SalaryDeposit.objects.create(
            salary_account=cls.salary_account,
            provider="OTHER_PROVIDER",
            provider_reference="FINANCIAL-SALARY-003",
            amount_minor=10000000,
            currency="NGN",
            status=SalaryDeposit.Status.PENDING,
        )

        cls.wallet = Wallet.objects.create(
            user=cls.customer,
            name="Financial Monitoring Savings",
            currency="NGN",
            ledger_account=cls.wallet_ledger,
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

        cls.transaction = LedgerTransaction.objects.create(
            reference="LEDGER-FINANCIAL-001",
            idempotency_key="LEDGER-IDEMPOTENCY-001",
            transaction_type=(
                LedgerTransaction.TransactionType.SALARY_DEPOSIT
            ),
            description="Customer salary deposit",
            status=LedgerTransaction.Status.POSTED,
        )

        cls.reversed_transaction = LedgerTransaction.objects.create(
            reference="LEDGER-FINANCIAL-002",
            idempotency_key="LEDGER-IDEMPOTENCY-002",
            transaction_type=LedgerTransaction.TransactionType.REFUND,
            description="Customer salary refund",
            status=LedgerTransaction.Status.REVERSED,
        )

        cls.debit_entry = LedgerEntry.objects.create(
            transaction=cls.transaction,
            account=cls.salary_ledger,
            direction=LedgerEntry.Direction.DEBIT,
            amount_minor=50000000,
        )

        cls.credit_entry = LedgerEntry.objects.create(
            transaction=cls.transaction,
            account=cls.wallet_ledger,
            direction=LedgerEntry.Direction.CREDIT,
            amount_minor=50000000,
        )

    def setUp(self):
        self.client.force_login(self.admin_user)

        self.request = RequestFactory().get("/admin/")
        self.request.user = self.admin_user

    def changelist_url(self, model):
        return reverse(
            f"admin:{model._meta.app_label}_"
            f"{model._meta.model_name}_changelist"
        )

    def test_all_financial_monitoring_pages_are_accessible(self):
        for model in FINANCIAL_MONITORING_MODELS:
            with self.subTest(model=model.__name__):
                response = self.client.get(
                    self.changelist_url(model)
                )

                self.assertEqual(response.status_code, 200)

    def test_all_financial_monitoring_records_are_read_only(self):
        for model in FINANCIAL_MONITORING_MODELS:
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

    # --------------------------------------------------------
    # SALARY DEPOSIT MONITORING
    # --------------------------------------------------------

    def test_salary_deposit_admin_displays_deposits(self):
        response = self.client.get(
            self.changelist_url(SalaryDeposit)
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.deposit.provider_reference,
        )

        self.assertContains(
            response,
            self.failed_deposit.provider_reference,
        )

    def test_salary_deposits_can_be_filtered_by_status(self):
        response = self.client.get(
            self.changelist_url(SalaryDeposit),
            {"status__exact": "FAILED"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)
        result_ids = [item.pk for item in results]

        self.assertEqual(
            result_ids,
            [self.failed_deposit.pk],
        )

    def test_salary_deposits_can_be_filtered_by_provider(self):
        response = self.client.get(
            self.changelist_url(SalaryDeposit),
            {"provider__exact": "OTHER_PROVIDER"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.other_provider_deposit.pk],
        )

    def test_salary_deposits_can_be_searched_by_reference(self):
        response = self.client.get(
            self.changelist_url(SalaryDeposit),
            {"q": "FINANCIAL-SALARY-001"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.deposit.pk],
        )

    def test_salary_deposits_can_be_searched_by_customer_email(self):
        response = self.client.get(
            self.changelist_url(SalaryDeposit),
            {"q": self.customer.email},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertIn(
            self.deposit.pk,
            [item.pk for item in results],
        )

    def test_salary_deposit_search_does_not_expose_account_number(self):
        model_admin = admin.site._registry[SalaryDeposit]

        self.assertNotIn(
            "salary_account__account_number",
            model_admin.search_fields,
        )

        self.assertNotIn(
            "account_number",
            model_admin.search_fields,
        )

    def test_salary_deposit_list_does_not_display_full_account_number(self):
        response = self.client.get(
            self.changelist_url(SalaryDeposit)
        )

        self.assertEqual(response.status_code, 200)

        self.assertNotContains(
            response,
            self.salary_account.account_number,
        )

    # --------------------------------------------------------
    # LEDGER ACCOUNT MONITORING
    # --------------------------------------------------------

    def test_ledger_accounts_are_displayed(self):
        response = self.client.get(
            self.changelist_url(LedgerAccount)
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.salary_ledger.name,
        )

        self.assertContains(
            response,
            self.wallet_ledger.name,
        )

    def test_ledger_accounts_can_be_filtered_by_account_type(self):
        response = self.client.get(
            self.changelist_url(LedgerAccount),
            {"account_type__exact": "WALLET"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        result_ids = [item.pk for item in results]

        self.assertIn(self.wallet_ledger.pk, result_ids)
        self.assertNotIn(self.salary_ledger.pk, result_ids)

    def test_ledger_accounts_can_be_searched_by_name(self):
        response = self.client.get(
            self.changelist_url(LedgerAccount),
            {"q": "Customer Salary Collection"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.salary_ledger.pk],
        )

    # --------------------------------------------------------
    # LEDGER TRANSACTION MONITORING
    # --------------------------------------------------------

    def test_ledger_transactions_are_displayed(self):
        response = self.client.get(
            self.changelist_url(LedgerTransaction)
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.transaction.reference,
        )

        self.assertContains(
            response,
            self.reversed_transaction.reference,
        )

    def test_ledger_transactions_can_be_filtered_by_status(self):
        response = self.client.get(
            self.changelist_url(LedgerTransaction),
            {"status__exact": "REVERSED"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.reversed_transaction.pk],
        )

    def test_ledger_transactions_can_be_filtered_by_type(self):
        response = self.client.get(
            self.changelist_url(LedgerTransaction),
            {"transaction_type__exact": "REFUND"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.reversed_transaction.pk],
        )

    def test_ledger_transactions_can_be_searched_by_reference(self):
        response = self.client.get(
            self.changelist_url(LedgerTransaction),
            {"q": self.transaction.reference},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.transaction.pk],
        )

    def test_ledger_transactions_can_be_searched_by_idempotency_key(self):
        response = self.client.get(
            self.changelist_url(LedgerTransaction),
            {"q": self.transaction.idempotency_key},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.transaction.pk],
        )

    # --------------------------------------------------------
    # LEDGER ENTRY MONITORING
    # --------------------------------------------------------

    def test_ledger_entries_are_displayed(self):
        response = self.client.get(
            self.changelist_url(LedgerEntry)
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(response, self.transaction.reference)

        self.assertContains(response, self.salary_ledger.name)

        self.assertContains(response, self.wallet_ledger.name)

    def test_ledger_entries_can_be_filtered_by_direction(self):
        response = self.client.get(
            self.changelist_url(LedgerEntry),
            {"direction__exact": "DEBIT"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.debit_entry.pk],
        )

    def test_ledger_entries_can_be_searched_by_transaction_reference(self):
        response = self.client.get(
            self.changelist_url(LedgerEntry),
            {"q": self.transaction.reference},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            len(results),
            2,
        )

    # --------------------------------------------------------
    # SPLIT EXECUTION MONITORING
    # --------------------------------------------------------

    def test_split_executions_are_displayed(self):
        response = self.client.get(
            self.changelist_url(SplitExecution)
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            self.deposit.provider_reference,
        )

    def test_split_executions_can_be_filtered_by_status(self):
        response = self.client.get(
            self.changelist_url(SplitExecution),
            {"status__exact": "PARTIALLY_COMPLETED"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.execution.pk],
        )

    def test_split_executions_can_be_searched_by_deposit_reference(self):
        response = self.client.get(
            self.changelist_url(SplitExecution),
            {"q": self.deposit.provider_reference},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.execution.pk],
        )

    # --------------------------------------------------------
    # SPLIT ALLOCATION MONITORING
    # --------------------------------------------------------

    def test_split_allocations_are_displayed(self):
        response = self.client.get(
            self.changelist_url(SplitAllocation)
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Insufficient funds at destination.",
        )

    def test_split_allocations_can_be_filtered_by_status(self):
        response = self.client.get(
            self.changelist_url(SplitAllocation),
            {"status__exact": "FAILED"},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.allocation.pk],
        )

    def test_split_allocations_can_be_searched_by_deposit_reference(self):
        response = self.client.get(
            self.changelist_url(SplitAllocation),
            {"q": self.deposit.provider_reference},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.allocation.pk],
        )

    def test_split_allocations_can_be_searched_by_customer_email(self):
        response = self.client.get(
            self.changelist_url(SplitAllocation),
            {"q": self.customer.email},
        )

        self.assertEqual(response.status_code, 200)

        results = list(response.context["cl"].result_list)

        self.assertEqual(
            [item.pk for item in results],
            [self.allocation.pk],
        )
