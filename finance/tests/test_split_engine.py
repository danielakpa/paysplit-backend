from django.test import TestCase
from django.db import IntegrityError, transaction
from django.contrib.auth import get_user_model

from finance.models import (
    SalaryAccount,
    Wallet,
    Beneficiary,
    SplitRule,
    SalaryDeposit,
    LedgerAccount,
    SplitExecution,
    SplitAllocation,
)

from finance.services.split_engine import (
    SalarySplitEngine,
    SplitEngineError,
)

from users.models import KYCVerification


User = get_user_model()


class SalarySplitEngineTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="splituser@example.com",
            password="TestPassword123!",
            first_name="Test",
            last_name="User",
        )

        self.kyc = KYCVerification.objects.create(
            user=self.user,
            document_type=KYCVerification.DocumentType.BVN,
            masked_document_number="*******1234",
            provider="TEST_PROVIDER",
            status=KYCVerification.Status.APPROVED,
        )

        self.salary_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Test Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="TEST_PROVIDER",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        self.wallet = Wallet.objects.create(
            user=self.user,
            name="Savings",
            currency="NGN",
            status=Wallet.Status.ACTIVE,
        )

        self.deposit = SalaryDeposit.objects.create(
            salary_account=self.salary_account,
            provider="TEST_PROVIDER",
            provider_reference="SALARY-TEST-001",
            amount_minor=10000000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

    # --------------------------------------------------
    # TEST HELPERS
    # --------------------------------------------------

    def create_fixed_rule(
        self,
        amount,
        priority=1,
        wallet=None,
    ):
        return SplitRule.objects.create(
            user=self.user,
            wallet=wallet or self.wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=amount,
            percentage=None,
            priority=priority,
        )

    def create_percentage_rule(
        self,
        percentage,
        priority=1,
        wallet=None,
    ):
        return SplitRule.objects.create(
            user=self.user,
            wallet=wallet or self.wallet,
            method=SplitRule.Method.PERCENTAGE,
            amount_minor=None,
            percentage=percentage,
            priority=priority,
        )

    def create_beneficiary(
        self,
        status=Beneficiary.Status.VERIFIED,
        currency="NGN",
        user=None,
    ):
        return Beneficiary.objects.create(
            user=user or self.user,
            name="Test Beneficiary",
            bank_name="Test Bank",
            bank_code="000001",
            account_number="0123456789",
            currency=currency,
            status=status,
        )

    def assert_destination_rejected(self, deposit=None):
        with self.assertRaises(SplitEngineError):
            SalarySplitEngine.validate_destinations(
                self.user,
                deposit or self.deposit,
                list(
                    self.user.split_rules.select_related(
                        "wallet",
                        "beneficiary",
                    )
                ),
            )

    def assert_execution_rejected(self):
        with self.assertRaises(SplitEngineError):
            SalarySplitEngine.create_execution(
                self.deposit.id,
                self.user,
            )

        self.assertEqual(
            SplitExecution.objects.count(),
            0,
        )

    # --------------------------------------------------
    # FIXED ALLOCATION
    # --------------------------------------------------

    def test_fixed_allocation_is_calculated(self):
        self.create_fixed_rule(amount=2000000)

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                self.user.split_rules.all(),
            )
        )

        self.assertEqual(len(allocations), 1)
        self.assertEqual(allocations[0]["amount_minor"], 2000000)
        self.assertEqual(remaining, 8000000)

    # --------------------------------------------------
    # PERCENTAGE ALLOCATION
    # --------------------------------------------------

    def test_percentage_uses_original_salary(self):
        self.create_percentage_rule(
            percentage="20.00",
            priority=1,
        )

        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )

        self.create_percentage_rule(
            percentage="30.00",
            priority=2,
            wallet=second_wallet,
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                self.user.split_rules.order_by(
                    "priority",
                    "created_at",
                    "id",
                ),
            )
        )

        self.assertEqual(
            allocations[0]["amount_minor"],
            2000000,
        )

        self.assertEqual(
            allocations[1]["amount_minor"],
            3000000,
        )

        self.assertEqual(remaining, 5000000)

    def test_percentage_rounds_down_to_minor_unit(self):
        self.deposit.amount_minor = 10001

        self.create_percentage_rule(
            percentage="33.33",
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                self.user.split_rules.all(),
            )
        )

        self.assertEqual(
            allocations[0]["amount_minor"],
            3333,
        )

        self.assertEqual(remaining, 6668)

    def test_percentage_exceeding_remaining_salary_is_skipped_and_later_rules_continue(self):
        percentage_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )
        later_wallet = Wallet.objects.create(
            user=self.user,
            name="Travel",
        )

        self.create_fixed_rule(
            amount=8000000,
            priority=1,
        )

        percentage_rule = self.create_percentage_rule(
            percentage="30.00",
            priority=2,
            wallet=percentage_wallet,
        )

        later_rule = self.create_fixed_rule(
            amount=1000000,
            priority=3,
            wallet=later_wallet,
        )

        allocations, remaining = SalarySplitEngine.calculate_allocations(
            self.deposit,
            self.user.split_rules.order_by(
                "priority",
                "created_at",
                "id",
            ),
        )

        self.assertEqual(len(allocations), 3)

        skipped = allocations[1]
        self.assertEqual(skipped["rule"].id, percentage_rule.id)
        self.assertEqual(skipped["status"], SplitAllocation.Status.SKIPPED)
        self.assertEqual(skipped["amount_minor"], 0)
        self.assertEqual(skipped["requested_amount_minor"], 3000000)
        self.assertEqual(skipped["available_amount_minor"], 2000000)
        self.assertEqual(
            skipped["failure_reason"],
            "Insufficient available salary.",
        )

        later = allocations[2]
        self.assertEqual(later["rule"].id, later_rule.id)
        self.assertEqual(later["status"], SplitAllocation.Status.PENDING)
        self.assertEqual(later["amount_minor"], 1000000)
        self.assertEqual(later["available_amount_minor"], 2000000)
        self.assertEqual(remaining, 1000000)

    # --------------------------------------------------
    # PRIORITY
    # --------------------------------------------------

    def test_rules_are_processed_by_priority(self):
        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )

        first_rule = self.create_fixed_rule(
            amount=1000000,
            priority=2,
        )

        second_rule = self.create_fixed_rule(
            amount=2000000,
            priority=1,
            wallet=second_wallet,
        )

        rules = self.user.split_rules.order_by(
            "priority",
            "created_at",
            "id",
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                rules,
            )
        )

        self.assertEqual(
            allocations[0]["rule"].id,
            second_rule.id,
        )

        self.assertEqual(
            allocations[1]["rule"].id,
            first_rule.id,
        )

        self.assertEqual(remaining, 7000000)

    def test_equal_priority_uses_creation_order(self):
        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )

        first_rule = self.create_fixed_rule(
            amount=1000000,
            priority=1,
        )

        second_rule = self.create_fixed_rule(
            amount=2000000,
            priority=1,
            wallet=second_wallet,
        )

        rules = self.user.split_rules.order_by(
            "priority",
            "created_at",
            "id",
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                rules,
            )
        )

        self.assertEqual(
            allocations[0]["rule"].id,
            first_rule.id,
        )

        self.assertEqual(
            allocations[1]["rule"].id,
            second_rule.id,
        )

        self.assertEqual(remaining, 7000000)

    # --------------------------------------------------
    # INSUFFICIENT FUNDS
    # --------------------------------------------------

    def test_fixed_allocation_is_skipped_when_insufficient(self):
        self.create_fixed_rule(
            amount=11000000,
            priority=1,
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                self.user.split_rules.all(),
            )
        )

        self.assertEqual(len(allocations), 1)

        self.assertEqual(
            allocations[0]["status"],
            SplitAllocation.Status.SKIPPED,
        )

        self.assertEqual(
            allocations[0]["amount_minor"],
            0,
        )
        self.assertEqual(
            allocations[0]["requested_amount_minor"],
            11000000,
        )
        self.assertEqual(
            allocations[0]["available_amount_minor"],
            10000000,
        )

        self.assertEqual(remaining, 10000000)

    # --------------------------------------------------
    # REMAINING SALARY
    # --------------------------------------------------

    def test_remaining_salary_is_preserved(self):
        self.create_fixed_rule(amount=3000000)

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                self.deposit,
                self.user.split_rules.all(),
            )
        )

        self.assertEqual(remaining, 7000000)

        self.assertEqual(
            sum(item["amount_minor"] for item in allocations),
            3000000,
        )

    # --------------------------------------------------
    # EXECUTION
    # --------------------------------------------------

    def test_execution_is_created(self):
        self.create_fixed_rule(amount=2000000)

        result = SalarySplitEngine.create_execution(
            self.deposit.id,
            self.user,
        )

        self.assertIsNotNone(result["execution"])

        self.assertEqual(
            result["execution"].status,
            SplitExecution.Status.PENDING,
        )

        self.assertEqual(
            SplitAllocation.objects.filter(
                execution=result["execution"]
            ).count(),
            1,
        )

        allocation = SplitAllocation.objects.get(
            execution=result["execution"]
        )
        self.assertEqual(allocation.requested_amount_minor, 2000000)
        self.assertEqual(allocation.available_amount_minor, 10000000)

    def test_duplicate_execution_is_prevented(self):
        self.create_fixed_rule(amount=2000000)

        SalarySplitEngine.create_execution(
            self.deposit.id,
            self.user,
        )

        with self.assertRaises(SplitEngineError):
            SalarySplitEngine.create_execution(
                self.deposit.id,
                self.user,
            )

        self.assertEqual(
            SplitExecution.objects.count(),
            1,
        )

    # --------------------------------------------------
    # WALLET DESTINATION VALIDATION
    # --------------------------------------------------

    def test_foreign_wallet_is_rejected(self):
        other_user = User.objects.create_user(
            email="otheruser@example.com",
            password="TestPassword123!",
        )

        foreign_wallet = Wallet.objects.create(
            user=other_user,
            name="Foreign Wallet",
        )

        self.create_fixed_rule(
            amount=100000,
            wallet=foreign_wallet,
        )

        self.assert_destination_rejected()

    def test_inactive_wallet_is_rejected(self):
        self.wallet.status = Wallet.Status.FROZEN
        self.wallet.save()

        self.create_fixed_rule(amount=100000)

        self.assert_destination_rejected()

    def test_wallet_currency_mismatch_is_rejected(self):
        self.wallet.currency = "USD"
        self.wallet.save()

        self.create_fixed_rule(amount=100000)

        self.assert_destination_rejected()

    # --------------------------------------------------
    # BENEFICIARY DESTINATION VALIDATION
    # --------------------------------------------------

    def test_unverified_beneficiary_is_rejected(self):
        beneficiary = self.create_beneficiary(
            status=Beneficiary.Status.PENDING,
        )

        SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        self.assert_destination_rejected()

    def test_foreign_beneficiary_is_rejected(self):
        other_user = User.objects.create_user(
            email="beneficiaryuser@example.com",
            password="TestPassword123!",
        )

        beneficiary = self.create_beneficiary(
            user=other_user,
        )

        SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        self.assert_destination_rejected()

    def test_beneficiary_currency_mismatch_is_rejected(self):
        beneficiary = self.create_beneficiary(
            currency="USD",
        )

        SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        self.assert_destination_rejected()

    def test_valid_beneficiary_is_accepted(self):
        beneficiary = self.create_beneficiary()

        SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        rules = list(
            self.user.split_rules.select_related(
                "wallet",
                "beneficiary",
            )
        )

        try:
            SalarySplitEngine.validate_destinations(
                self.user,
                self.deposit,
                rules,
            )
        except SplitEngineError as exc:
            self.fail(
                f"Valid beneficiary was rejected: {exc}"
            )

    # --------------------------------------------------
    # PREVIEW VALIDATION
    # --------------------------------------------------

    def test_preview_rejects_inactive_wallet(self):
        self.wallet.status = Wallet.Status.CLOSED
        self.wallet.save()

        self.create_fixed_rule(amount=100000)

        with self.assertRaises(SplitEngineError):
            SalarySplitEngine.preview(
                self.deposit.id,
                self.user,
            )

    def test_preview_does_not_create_execution(self):
        self.create_fixed_rule(amount=100000)

        result = SalarySplitEngine.preview(
            self.deposit.id,
            self.user,
        )

        self.assertEqual(
            result["remaining_minor"],
            9900000,
        )

        self.assertEqual(
            SplitExecution.objects.count(),
            0,
        )

    def test_preview_processes_rules_in_priority_order(self):
        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )

        lower_priority_rule = self.create_fixed_rule(
            amount=1000000,
            priority=2,
        )

        higher_priority_rule = self.create_fixed_rule(
            amount=2000000,
            priority=1,
            wallet=second_wallet,
        )

        result = SalarySplitEngine.preview(
            self.deposit.id,
            self.user,
        )

        allocations = result["allocations"]

        self.assertEqual(len(allocations), 2)

        self.assertEqual(
            allocations[0]["rule"].id,
            higher_priority_rule.id,
        )

        self.assertEqual(
            allocations[1]["rule"].id,
            lower_priority_rule.id,
        )

        self.assertEqual(
            SplitExecution.objects.count(),
            0,
        )

    def test_preview_equal_priority_uses_creation_order(self):
        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )

        first_rule = self.create_fixed_rule(
            amount=1000000,
            priority=1,
        )

        second_rule = self.create_fixed_rule(
            amount=2000000,
            priority=1,
            wallet=second_wallet,
        )

        result = SalarySplitEngine.preview(
            self.deposit.id,
            self.user,
        )

        allocations = result["allocations"]

        self.assertEqual(len(allocations), 2)

        self.assertEqual(
            allocations[0]["rule"].id,
            first_rule.id,
        )

        self.assertEqual(
            allocations[1]["rule"].id,
            second_rule.id,
        )

        self.assertEqual(
            SplitExecution.objects.count(),
            0,
        )

    # --------------------------------------------------
    # EXECUTION-LEVEL DESTINATION VALIDATION
    # --------------------------------------------------

    def test_execution_rejects_frozen_wallet(self):
        self.wallet.status = Wallet.Status.FROZEN
        self.wallet.save()

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    def test_execution_rejects_unverified_beneficiary(self):
        beneficiary = self.create_beneficiary(
            status=Beneficiary.Status.PENDING,
        )

        SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=100000,
            priority=1,
        )

        self.assert_execution_rejected()

    # --------------------------------------------------
    # KYC ELIGIBILITY
    # --------------------------------------------------

    def test_execution_rejects_missing_kyc(self):
        KYCVerification.objects.filter(
            user=self.user
        ).delete()

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    def test_execution_rejects_rejected_kyc(self):
        self.kyc.status = KYCVerification.Status.REJECTED
        self.kyc.save()

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    # --------------------------------------------------
    # SALARY ACCOUNT ELIGIBILITY
    # --------------------------------------------------

    def test_execution_rejects_suspended_salary_account(self):
        self.salary_account.status = SalaryAccount.Status.SUSPENDED
        self.salary_account.save()

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    def test_execution_rejects_missing_salary_ledger(self):
        self.salary_account.ledger_account = None
        self.salary_account.save(
            update_fields=["ledger_account"]
        )

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    # --------------------------------------------------
    # DEPOSIT VALIDATION
    # --------------------------------------------------

    def test_execution_rejects_unconfirmed_deposit(self):
        self.deposit.status = SalaryDeposit.Status.PENDING
        self.deposit.save()

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    def test_execution_rejects_deposit_currency_mismatch(self):
        self.deposit.currency = "USD"
        self.deposit.save(
            update_fields=["currency"]
        )

        self.create_fixed_rule(amount=100000)

        self.assert_execution_rejected()

    # --------------------------------------------------
    # DATABASE ALLOCATION CONSTRAINTS
    # --------------------------------------------------

    def test_zero_amount_skipped_allocation_is_allowed(self):
        self.create_fixed_rule(amount=100000)

        result = SalarySplitEngine.create_execution(
            self.deposit.id,
            self.user,
        )

        allocation = SplitAllocation.objects.get(
            execution=result["execution"]
        )

        allocation.amount_minor = 0
        allocation.status = SplitAllocation.Status.SKIPPED
        allocation.save(
            update_fields=["amount_minor", "status"]
        )

        allocation.refresh_from_db()

        self.assertEqual(allocation.amount_minor, 0)
        self.assertEqual(
            allocation.status,
            SplitAllocation.Status.SKIPPED,
        )

    def test_zero_amount_pending_allocation_is_rejected(self):
        self.assert_zero_amount_status_rejected(
            SplitAllocation.Status.PENDING
        )

    def test_zero_amount_successful_allocation_is_rejected(self):
        self.assert_zero_amount_status_rejected(
            SplitAllocation.Status.SUCCESSFUL
        )

    def test_zero_amount_failed_allocation_is_rejected(self):
        self.assert_zero_amount_status_rejected(
            SplitAllocation.Status.FAILED
        )

    def assert_zero_amount_status_rejected(self, status):
        self.create_fixed_rule(amount=100000)

        result = SalarySplitEngine.create_execution(
            self.deposit.id,
            self.user,
        )

        allocation = SplitAllocation.objects.get(
            execution=result["execution"]
        )

        allocation.amount_minor = 0
        allocation.status = SplitAllocation.Status.SKIPPED
        allocation.save(
            update_fields=["amount_minor", "status"]
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SplitAllocation.objects.filter(
                    pk=allocation.pk
                ).update(status=status)