"""
PaySplit — Financial Execution Service.

Responsibilities:
1. Post confirmed salary deposits into the double-entry ledger.
2. Execute wallet allocations.
3. Reserve beneficiary allocations for later provider payment.
4. Prevent duplicate financial processing.
5. Support safe retries.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from finance.models import (
    Beneficiary,
    Currency,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    Wallet,
)

from finance.services.ledger import (
    LedgerError,
    LedgerService,
)

from finance.services.split_engine import (
    SalarySplitEngine,
    SplitEngineError,
)


class FinancialExecutionError(Exception):
    """Raised when financial execution cannot proceed."""


class FinancialExecutionService:

    # --------------------------------------------------
    # SYSTEM ACCOUNT PROVISIONING
    # --------------------------------------------------

    @staticmethod
    def get_system_account(account_type, currency):
        """
        Retrieve or create a system ledger account.

        System accounts are shared accounting accounts and
        must never belong to individual customers.
        """

        configurations = {
            LedgerAccount.AccountType.EXTERNAL_CLEARING: (
                "External Clearing",
                LedgerAccount.NormalBalance.DEBIT,
            ),
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE: (
                "Beneficiary Payable",
                LedgerAccount.NormalBalance.CREDIT,
            ),
        }

        if account_type not in configurations:
            raise FinancialExecutionError(
                "Unsupported system ledger account type."
            )

        name, normal_balance = configurations[account_type]

        account, _ = LedgerAccount.objects.get_or_create(
            account_type=account_type,
            currency=currency,
            is_system=True,
            defaults={
                "name": name,
                "normal_balance": normal_balance,
                "user": None,
            },
        )

        if (
            not account.is_system
            or account.user_id is not None
            or account.normal_balance != normal_balance
            or account.currency != currency
        ):
            raise FinancialExecutionError(
                "System ledger account configuration is invalid."
            )

        return account

    # --------------------------------------------------
    # SALARY DEPOSIT POSTING
    # --------------------------------------------------

    @staticmethod
    @transaction.atomic
    def post_confirmed_salary_deposit(deposit_id):
        """
        Record a confirmed salary deposit exactly once.

        Accounting:

            Debit:  External Clearing
            Credit: Customer Salary Collection

        No external payment is initiated here.
        """

        try:
            deposit = (
                SalaryDeposit.objects
                .select_for_update(of=("self",))
                .select_related(
                    "salary_account",
                    "salary_account__ledger_account",
                )
                .get(id=deposit_id)
            )
        except SalaryDeposit.DoesNotExist:
            raise FinancialExecutionError(
                "Salary deposit was not found."
            )

        if deposit.status != SalaryDeposit.Status.CONFIRMED:
            raise FinancialExecutionError(
                "Only confirmed salary deposits can be posted."
            )

        if deposit.amount_minor <= 0:
            raise FinancialExecutionError(
                "Salary deposit amount must be positive."
            )

        salary_account = deposit.salary_account
        customer_ledger = salary_account.ledger_account

        if salary_account.status != SalaryAccount.Status.ACTIVE:
            raise FinancialExecutionError(
                "Salary account is not active."
            )

        if customer_ledger is None:
            raise FinancialExecutionError(
                "Salary account has no linked ledger account."
            )

        if (
            customer_ledger.is_system
            or customer_ledger.user_id != salary_account.user_id
            or customer_ledger.account_type
            != LedgerAccount.AccountType.SALARY_COLLECTION
            or customer_ledger.currency != deposit.currency
            or customer_ledger.normal_balance
            != LedgerAccount.NormalBalance.CREDIT
        ):
            raise FinancialExecutionError(
                "Salary collection ledger account is invalid."
            )

        if salary_account.currency != deposit.currency:
            raise FinancialExecutionError(
                "Deposit currency does not match salary account."
            )

        # Return the original transaction if already linked.
        if deposit.ledger_transaction_id:
            return deposit.ledger_transaction

        clearing_account = (
            FinancialExecutionService.get_system_account(
                LedgerAccount.AccountType.EXTERNAL_CLEARING,
                deposit.currency,
            )
        )

        ledger_transaction = LedgerService.post_transaction(
            reference=f"salary-deposit-{deposit.id}",
            idempotency_key=f"salary-deposit-{deposit.id}",
            transaction_type=(
                LedgerTransaction.TransactionType.SALARY_DEPOSIT
            ),
            description=(
                f"Confirmed salary deposit {deposit.provider_reference}"
            ),
            entries=[
                {
                    "account_id": clearing_account.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": deposit.amount_minor,
                },
                {
                    "account_id": customer_ledger.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": deposit.amount_minor,
                },
            ],
        )

        deposit.ledger_transaction = ledger_transaction
        deposit.save(update_fields=["ledger_transaction"])

        return ledger_transaction

    # --------------------------------------------------
    # DESTINATION VALIDATION
    # --------------------------------------------------

    @staticmethod
    def _get_wallet_ledger_account(allocation, user):
        wallet = allocation.rule.wallet

        if wallet is None:
            raise FinancialExecutionError(
                "Wallet destination was not found."
            )

        if wallet.user_id != user.id:
            raise FinancialExecutionError(
                "Wallet does not belong to this customer."
            )

        if wallet.status != Wallet.Status.ACTIVE:
            raise FinancialExecutionError(
                "Wallet is not active."
            )

        if wallet.ledger_account_id is None:
            raise FinancialExecutionError(
                "Wallet has no linked ledger account."
            )

        account = wallet.ledger_account

        if (
            account.is_system
            or account.user_id != user.id
            or account.account_type != LedgerAccount.AccountType.WALLET
            or account.currency != wallet.currency
            or account.normal_balance
            != LedgerAccount.NormalBalance.CREDIT
        ):
            raise FinancialExecutionError(
                "Wallet ledger account is invalid."
            )

        return account

    @staticmethod
    def _get_beneficiary_payable_account(allocation, user):
        beneficiary = allocation.rule.beneficiary

        if beneficiary is None:
            raise FinancialExecutionError(
                "Beneficiary destination was not found."
            )

        if beneficiary.user_id != user.id:
            raise FinancialExecutionError(
                "Beneficiary does not belong to this customer."
            )

        if beneficiary.status != Beneficiary.Status.VERIFIED:
            raise FinancialExecutionError(
                "Beneficiary is not verified."
            )

        if beneficiary.currency != allocation.execution.deposit.currency:
            raise FinancialExecutionError(
                "Beneficiary currency does not match salary currency."
            )

        return FinancialExecutionService.get_system_account(
            LedgerAccount.AccountType.BENEFICIARY_PAYABLE,
            beneficiary.currency,
        )

    # --------------------------------------------------
    # PROCESS ONE ALLOCATION
    # --------------------------------------------------

    @staticmethod
    def _process_allocation(allocation, salary_ledger, user):
        """
        Process one allocation.

        Wallet:
            Debit Salary Collection
            Credit Wallet

        Beneficiary:
            Debit Salary Collection
            Credit Beneficiary Payable

        Beneficiary funds remain reserved until Feature 11
        confirms the actual external payment.
        """

        if allocation.status == SplitAllocation.Status.SKIPPED:
            return

        if allocation.ledger_transaction_id:
            return

        if allocation.amount_minor <= 0:
            raise FinancialExecutionError(
                "Allocation amount must be positive."
            )

        rule = allocation.rule

        if rule.user_id != user.id:
            raise FinancialExecutionError(
                "Split rule does not belong to this customer."
            )

        if rule.wallet_id:
            destination = (
                FinancialExecutionService._get_wallet_ledger_account(
                    allocation,
                    user,
                )
            )

            transaction_type = (
                LedgerTransaction.TransactionType.WALLET_ALLOCATION
            )

            allocation_status = SplitAllocation.Status.SUCCESSFUL

            description = (
                f"Salary allocation to wallet {rule.wallet.name}"
            )

        elif rule.beneficiary_id:
            destination = (
                FinancialExecutionService._get_beneficiary_payable_account(
                    allocation,
                    user,
                )
            )

            transaction_type = (
                LedgerTransaction.TransactionType.BENEFICIARY_TRANSFER
            )

            # This is a reservation, not a completed bank payment.
            allocation_status = SplitAllocation.Status.PENDING

            description = (
                f"Salary funds reserved for beneficiary "
                f"{rule.beneficiary.name}"
            )

        else:
            raise FinancialExecutionError(
                "Split rule has no valid destination."
            )

        if destination.currency != salary_ledger.currency:
            raise FinancialExecutionError(
                "Destination currency does not match salary currency."
            )

        # Lock both accounts before checking available funds.
        locked_accounts = list(
            LedgerAccount.objects.select_for_update()
            .filter(
                id__in=[salary_ledger.id, destination.id]
            )
            .order_by("id")
        )

        account_map = {
            account.id: account
            for account in locked_accounts
        }

        if len(account_map) != 2:
            raise FinancialExecutionError(
                "One or more ledger accounts could not be locked."
            )

        salary_ledger = account_map[salary_ledger.id]
        destination = account_map[destination.id]

        available_balance = LedgerService.get_account_balance(
            salary_ledger.id
        )

        if available_balance < allocation.amount_minor:
            raise FinancialExecutionError(
                "Insufficient salary collection balance."
            )

        # The stable allocation ID makes retries idempotent.
        ledger_transaction = LedgerService.post_transaction(
            reference=f"split-allocation-{allocation.id}",
            idempotency_key=f"split-allocation-{allocation.id}",
            transaction_type=transaction_type,
            description=description,
            entries=[
                {
                    "account_id": salary_ledger.id,
                    "direction": LedgerEntry.Direction.DEBIT,
                    "amount_minor": allocation.amount_minor,
                },
                {
                    "account_id": destination.id,
                    "direction": LedgerEntry.Direction.CREDIT,
                    "amount_minor": allocation.amount_minor,
                },
            ],
        )

        allocation.ledger_transaction = ledger_transaction
        allocation.status = allocation_status
        allocation.failure_reason = ""

        allocation.save(
            update_fields=[
                "ledger_transaction",
                "status",
                "failure_reason",
            ]
        )

    # --------------------------------------------------
    # EXECUTE SALARY SPLIT
    # --------------------------------------------------

    @staticmethod
    @transaction.atomic
    def execute_split(deposit_id, user):
        """
        Execute a previously confirmed salary deposit.

        This method:
        1. Locks the deposit.
        2. Verifies financial eligibility.
        3. Posts the salary deposit if necessary.
        4. Creates a split execution if one does not exist.
        5. Processes each allocation.
        6. Updates execution totals and status.

        Repeated calls do not duplicate ledger transactions.
        """

        # Lock only the SalaryDeposit row.
        # Avoid nullable joins inside the locking query.
        try:
            deposit = (
                SalaryDeposit.objects
                .select_for_update(of=("self",))
                .get(id=deposit_id)
            )
        except SalaryDeposit.DoesNotExist:
            raise FinancialExecutionError(
                "Salary deposit was not found."
            )

        # Check ownership separately.
        if deposit.salary_account.user_id != user.id:
            raise FinancialExecutionError(
                "Salary deposit was not found."
            )

        if deposit.status != SalaryDeposit.Status.CONFIRMED:
            raise FinancialExecutionError(
                "Only confirmed salary deposits can be executed."
            )

        try:
            salary_account = SalarySplitEngine.check_eligibility(user)
        except SplitEngineError as exc:
            raise FinancialExecutionError(str(exc)) from exc

        if deposit.currency != salary_account.currency:
            raise FinancialExecutionError(
                "Deposit currency does not match salary account."
            )

        # Ensure incoming salary is recorded before allocation.
        FinancialExecutionService.post_confirmed_salary_deposit(
            deposit.id
        )

        salary_ledger = salary_account.ledger_account

        # Reuse an existing execution when retrying.
        execution = (
            SplitExecution.objects
            .select_for_update()
            .filter(deposit=deposit)
            .first()
        )

        if execution is None:
            try:
                result = SalarySplitEngine.create_execution(
                    deposit.id,
                    user,
                )
            except SplitEngineError as exc:
                raise FinancialExecutionError(str(exc)) from exc

            execution = result["execution"]

            execution = (
                SplitExecution.objects
                .select_for_update()
                .get(id=execution.id)
            )

        if execution.total_salary_minor != deposit.amount_minor:
            raise FinancialExecutionError(
                "Split execution salary amount is inconsistent."
            )

        # Lock allocation rows only, not nullable related rows.
        allocations = list(
            SplitAllocation.objects
            .select_for_update(of=("self",))
            .filter(execution=execution)
            .select_related(
                "rule",
                "rule__wallet",
                "rule__wallet__ledger_account",
                "rule__beneficiary",
            )
            .order_by("id")
        )

        for allocation in allocations:

            if allocation.status == SplitAllocation.Status.SKIPPED:
                continue

            if allocation.ledger_transaction_id:
                continue

            try:
                # Isolate each allocation with a database savepoint.
                with transaction.atomic():
                    FinancialExecutionService._process_allocation(
                        allocation,
                        salary_ledger,
                        user,
                    )

            except (
                ValidationError,
                LedgerError,
                FinancialExecutionError,
            ) as exc:
                allocation.status = SplitAllocation.Status.FAILED
                allocation.failure_reason = str(exc)[:255]

                allocation.save(
                    update_fields=[
                        "status",
                        "failure_reason",
                    ]
                )

        # Refresh allocation state after processing.
        allocations = list(
            SplitAllocation.objects.filter(
                execution=execution
            )
        )

        total_allocated = sum(
            allocation.amount_minor
            for allocation in allocations
            if allocation.ledger_transaction_id
        )

        pending_beneficiary = any(
            allocation.status == SplitAllocation.Status.PENDING
            and allocation.ledger_transaction_id is not None
            for allocation in allocations
        )

        successful_wallet = any(
            allocation.status == SplitAllocation.Status.SUCCESSFUL
            for allocation in allocations
        )

        failed_allocations = any(
            allocation.status == SplitAllocation.Status.FAILED
            for allocation in allocations
        )

        skipped_allocations = any(
            allocation.status == SplitAllocation.Status.SKIPPED
            for allocation in allocations
        )

        if pending_beneficiary:
            if successful_wallet or failed_allocations:
                execution.status = (
                    SplitExecution.Status.PARTIALLY_COMPLETED
                )
            else:
                execution.status = SplitExecution.Status.PENDING

            execution.completed_at = None

        elif failed_allocations or skipped_allocations:
            if total_allocated > 0:
                execution.status = (
                    SplitExecution.Status.PARTIALLY_COMPLETED
                )
            else:
                execution.status = SplitExecution.Status.FAILED

            execution.completed_at = timezone.now()

        else:
            execution.status = SplitExecution.Status.SUCCESSFUL
            execution.completed_at = timezone.now()

        execution.total_allocated_minor = total_allocated

        execution.save(
            update_fields=[
                "status",
                "total_allocated_minor",
                "completed_at",
            ]
        )

        return execution
