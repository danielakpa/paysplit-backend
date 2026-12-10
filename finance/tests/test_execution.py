from django.test import TestCase
from django.contrib.auth import get_user_model

from users.models import KYCVerification

from finance.models import (
    Beneficiary,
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

from finance.services.execution import (
    FinancialExecutionService,
    FinancialExecutionError,
)

from finance.services.ledger import LedgerService


User = get_user_model()


class FinancialExecutionTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="execution@example.com",
            password="TestPassword123!",
            first_name="Execution",
            last_name="Tester",
        )

        # Approved KYC.
        KYCVerification.objects.create(
            user=self.user,
            document_type=KYCVerification.DocumentType.BVN,
            masked_document_number="*******1234",
            provider="TEST_PROVIDER",
            status=KYCVerification.Status.APPROVED,
        )

        # Customer salary ledger account.
        self.salary_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Customer Salary Collection",
            account_type=LedgerAccount.AccountType.SALARY_COLLECTION,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        # Active salary account.
        self.salary_account = SalaryAccount.objects.create(
            user=self.user,
            provider="TEST_PROVIDER",
            currency="NGN",
            status=SalaryAccount.Status.ACTIVE,
            ledger_account=self.salary_ledger,
        )

        # Customer wallet ledger account.
        self.wallet_ledger = LedgerAccount.objects.create(
            user=self.user,
            name="Savings Wallet",
            account_type=LedgerAccount.AccountType.WALLET,
            currency="NGN",
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
            is_system=False,
        )

        self.wallet = Wallet.objects.create(
            user=self.user,
            name="Savings",
            currency="NGN",
            status=Wallet.Status.ACTIVE,
            ledger_account=self.wallet_ledger,
        )

        # Confirmed salary deposit.
        self.deposit = SalaryDeposit.objects.create(
            salary_account=self.salary_account,
            provider="TEST_PROVIDER",
            provider_reference="EXECUTION-SALARY-001",
            amount_minor=10_000_000,
            currency="NGN",
            status=SalaryDeposit.Status.CONFIRMED,
        )

    # --------------------------------------------------
    # TEST HELPERS
    # --------------------------------------------------

    def create_wallet_rule(self, amount, priority=1, wallet=None):
        return SplitRule.objects.create(
            user=self.user,
            wallet=wallet or self.wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=amount,
            percentage=None,
            priority=priority,
        )

    def create_beneficiary_rule(self, amount, priority=1):
        beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="Test Beneficiary",
            bank_name="Test Bank",
            bank_code="000001",
            account_number="0123456789",
            currency="NGN",
            status=Beneficiary.Status.VERIFIED,
        )

        rule = SplitRule.objects.create(
            user=self.user,
            beneficiary=beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=amount,
            percentage=None,
            priority=priority,
        )

        return beneficiary, rule

    def get_system_account(self, account_type):
        return LedgerAccount.objects.get(
            account_type=account_type,
            currency="NGN",
            is_system=True,
        )

    # --------------------------------------------------
    # SALARY DEPOSIT POSTING
    # --------------------------------------------------

    def test_confirmed_salary_deposit_is_posted(self):
        ledger_transaction = (
            FinancialExecutionService.post_confirmed_salary_deposit(
                self.deposit.id
            )
        )

        self.assertIsNotNone(ledger_transaction)

        self.deposit.refresh_from_db()

        self.assertEqual(
            self.deposit.ledger_transaction_id,
            ledger_transaction.id,
        )

        self.assertEqual(
            ledger_transaction.transaction_type,
            LedgerTransaction.TransactionType.SALARY_DEPOSIT,
        )

        self.assertEqual(
            ledger_transaction.entries.count(),
            2,
        )

        external_clearing = self.get_system_account(
            LedgerAccount.AccountType.EXTERNAL_CLEARING
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                external_clearing.id
            ),
            10_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            10_000_000,
        )

    def test_salary_deposit_posting_is_idempotent(self):
        first = (
            FinancialExecutionService.post_confirmed_salary_deposit(
                self.deposit.id
            )
        )

        second = (
            FinancialExecutionService.post_confirmed_salary_deposit(
                self.deposit.id
            )
        )

        self.assertEqual(first.id, second.id)

        self.assertEqual(
            LedgerTransaction.objects.count(),
            1,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            2,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            10_000_000,
        )

    def test_unconfirmed_salary_deposit_is_rejected(self):
        self.deposit.status = SalaryDeposit.Status.PENDING
        self.deposit.save(update_fields=["status"])

        with self.assertRaises(FinancialExecutionError):
            FinancialExecutionService.post_confirmed_salary_deposit(
                self.deposit.id
            )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            0,
        )

    # --------------------------------------------------
    # WALLET ALLOCATION
    # --------------------------------------------------

    def test_wallet_allocation_moves_funds_correctly(self):
        self.create_wallet_rule(
            amount=2_000_000,
        )

        execution = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        self.assertEqual(
            execution.status,
            SplitExecution.Status.SUCCESSFUL,
        )

        self.assertEqual(
            execution.total_salary_minor,
            10_000_000,
        )

        self.assertEqual(
            execution.total_allocated_minor,
            2_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.wallet_ledger.id
            ),
            2_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            8_000_000,
        )

        allocation = SplitAllocation.objects.get(
            execution=execution
        )

        self.assertEqual(
            allocation.status,
            SplitAllocation.Status.SUCCESSFUL,
        )

        self.assertIsNotNone(
            allocation.ledger_transaction_id
        )

    # --------------------------------------------------
    # BENEFICIARY RESERVATION
    # --------------------------------------------------

    def test_beneficiary_allocation_is_reserved_not_paid(self):
        beneficiary, rule = self.create_beneficiary_rule(
            amount=2_000_000,
        )

        execution = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        allocation = SplitAllocation.objects.get(
            execution=execution,
            rule=rule,
        )

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(
            allocation.status,
            SplitAllocation.Status.PENDING,
        )

        self.assertIsNotNone(
            allocation.ledger_transaction_id
        )

        self.assertEqual(
            execution.status,
            SplitExecution.Status.PENDING,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                payable_account.id
            ),
            2_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            8_000_000,
        )

        self.assertEqual(
            allocation.rule.beneficiary_id,
            beneficiary.id,
        )

    # --------------------------------------------------
    # MIXED ALLOCATIONS
    # --------------------------------------------------

    def test_wallet_and_beneficiary_allocations_are_both_recorded(self):
        self.create_wallet_rule(
            amount=1_000_000,
            priority=1,
        )

        self.create_beneficiary_rule(
            amount=1_000_000,
            priority=2,
        )

        execution = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        payable_account = self.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE
        )

        self.assertEqual(
            execution.status,
            SplitExecution.Status.PARTIALLY_COMPLETED,
        )

        self.assertEqual(
            execution.total_allocated_minor,
            2_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.wallet_ledger.id
            ),
            1_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                payable_account.id
            ),
            1_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            8_000_000,
        )

    # --------------------------------------------------
    # DUPLICATE EXECUTION PROTECTION
    # --------------------------------------------------

    def test_repeated_execution_does_not_duplicate_allocations(self):
        self.create_wallet_rule(
            amount=2_000_000,
        )

        first = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        second = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        self.assertEqual(first.id, second.id)

        self.assertEqual(
            SplitExecution.objects.count(),
            1,
        )

        self.assertEqual(
            LedgerTransaction.objects.count(),
            2,
        )

        self.assertEqual(
            LedgerEntry.objects.count(),
            4,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.wallet_ledger.id
            ),
            2_000_000,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            8_000_000,
        )

    # --------------------------------------------------
    # SKIPPED ALLOCATIONS
    # --------------------------------------------------

    def test_skipped_allocation_does_not_move_money(self):
        self.create_wallet_rule(
            amount=11_000_000,
        )

        execution = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        allocation = SplitAllocation.objects.get(
            execution=execution
        )

        self.assertEqual(
            allocation.status,
            SplitAllocation.Status.SKIPPED,
        )

        self.assertIsNone(
            allocation.ledger_transaction_id
        )

        self.assertEqual(
            execution.total_allocated_minor,
            0,
        )

        self.assertEqual(
            execution.status,
            SplitExecution.Status.SUCCESSFUL,
        )

        # Only the incoming salary transaction exists.
        self.assertEqual(
            LedgerTransaction.objects.count(),
            1,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            10_000_000,
        )

    # --------------------------------------------------
    # INVALID DESTINATION
    # --------------------------------------------------

    def test_wallet_without_ledger_account_is_not_processed(self):
        wallet_without_ledger = Wallet.objects.create(
            user=self.user,
            name="Unlinked Wallet",
            currency="NGN",
            status=Wallet.Status.ACTIVE,
        )

        self.create_wallet_rule(
            amount=2_000_000,
            wallet=wallet_without_ledger,
        )

        execution = FinancialExecutionService.execute_split(
            self.deposit.id,
            self.user,
        )

        allocation = SplitAllocation.objects.get(
            execution=execution
        )

        self.assertEqual(
            allocation.status,
            SplitAllocation.Status.FAILED,
        )

        self.assertIsNone(
            allocation.ledger_transaction_id
        )

        self.assertEqual(
            execution.status,
            SplitExecution.Status.FAILED,
        )

        self.assertEqual(
            LedgerService.get_account_balance(
                self.salary_ledger.id
            ),
            10_000_000,
        )