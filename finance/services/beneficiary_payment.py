"""
PaySplit — Beneficiary Payment Service.

Responsibilities:
1. Initiate beneficiary transfers through the selected provider.
2. Persist payment attempts and provider references.
3. Keep uncertain transfers unresolved for reconciliation.
4. Settle reserved beneficiary funds after confirmed success.
5. Release reserved funds after definitive failure.
6. Keep split execution status synchronized.

No provider operation writes directly to the ledger.
All financial movements go through LedgerService.
"""

from django.db import transaction
from django.utils import timezone

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentAttempt,
    SplitAllocation,
    SplitExecution,
)
from finance.providers.base import PaymentProviderError

from finance.providers.router import PaymentProviderRouter

from finance.services.execution import (
    FinancialExecutionService,
)

from finance.services.ledger import LedgerService


class BeneficiaryPaymentError(Exception):
    """Base error for beneficiary payment operations."""


class BeneficiaryPaymentService:

    # --------------------------------------------------
    # INITIATE BENEFICIARY PAYMENT
    # --------------------------------------------------

    @staticmethod
    def initiate_beneficiary_payment(allocation_id, user):
        """
        Initiate an external payment for a reserved beneficiary allocation.

        The attempt is saved before the provider request.

        Provider/network uncertainty is recorded as UNKNOWN.
        Internal settlement errors are allowed to propagate.
        """

        if not user or not user.is_authenticated:
            raise BeneficiaryPaymentError(
                "An authenticated customer is required."
            )

        with transaction.atomic():

            try:
                allocation = (
                    SplitAllocation.objects
                    .select_for_update(of=("self",))
                    .select_related(
                        "execution",
                        "execution__deposit",
                        "execution__deposit__salary_account",
                        "rule",
                        "rule__beneficiary",
                    )
                    .get(id=allocation_id)
                )
            except SplitAllocation.DoesNotExist:
                raise BeneficiaryPaymentError(
                    "Beneficiary allocation was not found."
                )

            deposit = allocation.execution.deposit
            salary_account = deposit.salary_account

            if salary_account.user_id != user.id:
                raise BeneficiaryPaymentError(
                    "Beneficiary allocation was not found."
                )

            if not allocation.rule.beneficiary_id:
                raise BeneficiaryPaymentError(
                    "This allocation is not a beneficiary allocation."
                )

            beneficiary = allocation.rule.beneficiary

            if beneficiary.user_id != user.id:
                raise BeneficiaryPaymentError(
                    "Beneficiary does not belong to this customer."
                )

            if beneficiary.status != beneficiary.Status.VERIFIED:
                raise BeneficiaryPaymentError(
                    "Beneficiary must be verified before payment."
                )

            if allocation.status != SplitAllocation.Status.PENDING:
                raise BeneficiaryPaymentError(
                    "Only pending beneficiary allocations can be paid."
                )

            if not allocation.ledger_transaction_id:
                raise BeneficiaryPaymentError(
                    "Beneficiary funds have not been reserved."
                )

            if allocation.amount_minor <= 0:
                raise BeneficiaryPaymentError(
                    "Payment amount must be positive."
                )

            if beneficiary.currency != deposit.currency:
                raise BeneficiaryPaymentError(
                    "Beneficiary currency does not match the salary currency."
                )

            if salary_account.currency != beneficiary.currency:
                raise BeneficiaryPaymentError(
                    "Salary account currency does not match the beneficiary."
                )

            existing_attempt = (
                PaymentAttempt.objects
                .select_for_update()
                .filter(allocation=allocation)
                .order_by("-attempt_number")
                .first()
            )

            if existing_attempt:

                if existing_attempt.status == PaymentAttempt.Status.SUCCESSFUL:
                    return existing_attempt

                if existing_attempt.status in (
                    PaymentAttempt.Status.PENDING,
                    PaymentAttempt.Status.UNKNOWN,
                ):
                    return existing_attempt

                raise BeneficiaryPaymentError(
                    "This allocation already has a completed failed attempt. "
                    "A retry requires a separate recovery process."
                )

            provider = PaymentProviderRouter.get_payout_provider(
                user.country
            )

            attempt = PaymentAttempt.objects.create(
                allocation=allocation,
                provider=provider.provider_name,
                reference=f"beneficiary-payment-{allocation.id}",
                idempotency_key=f"beneficiary-payment-{allocation.id}",
                attempt_number=1,
                amount_minor=allocation.amount_minor,
                currency=beneficiary.currency,
                status=PaymentAttempt.Status.PENDING,
            )

        # --------------------------------------------------
        # PROVIDER REQUEST
        # --------------------------------------------------

        try:
            response = provider.initiate_transfer(
                beneficiary=beneficiary,
                amount_minor=attempt.amount_minor,
                reference=attempt.reference,
                idempotency_key=attempt.idempotency_key,
            )

        except PaymentProviderError:
            # A network/provider exception does not prove that
            # the provider rejected the transfer.
            return BeneficiaryPaymentService._mark_attempt_unknown(
                attempt.id,
                "Provider response could not be confirmed.",
            )

        # --------------------------------------------------
        # VALIDATE PROVIDER RESPONSE
        # --------------------------------------------------

        if not isinstance(response, dict):
            return BeneficiaryPaymentService._mark_attempt_unknown(
                attempt.id,
                "Provider returned an invalid transfer response.",
            )

        provider_reference = response.get("provider_reference")
        response_status = response.get("status")
        response_amount = response.get("amount_minor")
        response_currency = response.get("currency")

        valid_reference = (
            isinstance(provider_reference, str)
            and bool(provider_reference.strip())
        )

        if valid_reference:
            provider_reference = provider_reference.strip()
        else:
            provider_reference = None

        valid_status = response_status in (
            "PENDING",
            "SUCCESSFUL",
            "FAILED",
        )

        valid_amount = (
            type(response_amount) is int
            and response_amount == attempt.amount_minor
        )

        valid_currency = response_currency == attempt.currency

        # If the provider returned a usable reference, preserve it.
        # This allows later status reconciliation even if another
        # response field was invalid.
        if not (
            valid_reference
            and valid_status
            and valid_amount
            and valid_currency
        ):

            return BeneficiaryPaymentService._mark_attempt_unknown(
                attempt.id,
                "Provider returned an invalid or inconsistent transfer response.",
                provider_reference=provider_reference,
                response_status=(
                    response_status if valid_status else None
                ),
            )

        sanitized_response = {
            "status": response_status,
            "reference": attempt.reference,
            "provider_reference": provider_reference,
            "amount_minor": response_amount,
            "currency": response_currency,
        }

        # --------------------------------------------------
        # PERSIST PROVIDER REFERENCE
        # --------------------------------------------------

        with transaction.atomic():

            locked_attempt = (
                PaymentAttempt.objects
                .select_for_update()
                .get(id=attempt.id)
            )

            if locked_attempt.status in (
                PaymentAttempt.Status.SUCCESSFUL,
                PaymentAttempt.Status.FAILED,
            ):
                return locked_attempt

            if (
                locked_attempt.provider_reference
                and locked_attempt.provider_reference != provider_reference
            ):
                raise BeneficiaryPaymentError(
                    "Provider returned a conflicting transfer reference."
                )

            locked_attempt.provider_reference = provider_reference
            locked_attempt.provider_response = sanitized_response
            locked_attempt.status = PaymentAttempt.Status.PENDING
            locked_attempt.failure_reason = ""

            locked_attempt.save(
                update_fields=[
                    "provider_reference",
                    "provider_response",
                    "status",
                    "failure_reason",
                    "updated_at",
                ]
            )

        # --------------------------------------------------
        # PROCESS DEFINITIVE PROVIDER RESULT
        # --------------------------------------------------

        if response_status in ("SUCCESSFUL", "FAILED"):

            # Do not catch settlement errors here.
            # A ledger/application failure must be visible and
            # must not be disguised as a provider timeout.
            BeneficiaryPaymentService.process_transfer_update(
                provider_name=provider.provider_name,
                provider_reference=provider_reference,
                status=response_status,
                amount_minor=response_amount,
                currency=response_currency,
            )

        return PaymentAttempt.objects.get(id=attempt.id)

    # --------------------------------------------------
    # MARK UNCERTAIN ATTEMPT
    # --------------------------------------------------

    @staticmethod
    def _mark_attempt_unknown(
        attempt_id,
        reason,
        provider_reference=None,
        response_status=None,
    ):
        """
        Preserve an unresolved attempt for later reconciliation.

        Never overwrite a terminal successful or failed attempt.
        """

        with transaction.atomic():

            attempt = (
                PaymentAttempt.objects
                .select_for_update()
                .get(id=attempt_id)
            )

            if attempt.status in (
                PaymentAttempt.Status.SUCCESSFUL,
                PaymentAttempt.Status.FAILED,
            ):
                return attempt

            if (
                provider_reference
                and attempt.provider_reference
                and attempt.provider_reference != provider_reference
            ):
                raise BeneficiaryPaymentError(
                    "Provider returned a conflicting transfer reference."
                )

            if provider_reference:
                attempt.provider_reference = provider_reference

            if response_status:
                attempt.provider_response = {
                    "status": response_status,
                    "reference": attempt.reference,
                    "provider_reference": provider_reference,
                    "reconciliation_required": True,
                }

            attempt.status = PaymentAttempt.Status.UNKNOWN
            attempt.failure_reason = reason

            attempt.save(
                update_fields=[
                    "provider_reference",
                    "provider_response",
                    "status",
                    "failure_reason",
                    "updated_at",
                ]
            )

        return PaymentAttempt.objects.get(id=attempt_id)

    # --------------------------------------------------
    # PROCESS PROVIDER TRANSFER UPDATE
    # --------------------------------------------------

    @staticmethod
    @transaction.atomic
    def process_transfer_update(
        provider_name,
        provider_reference,
        status,
        amount_minor,
        currency,
    ):
        """
        Process an authenticated provider transfer update.

        Call only after verifying a webhook signature or obtaining
        a trusted provider status response.

        Supported statuses:
            PENDING
            SUCCESSFUL
            FAILED
        """

        if not provider_reference:
            raise BeneficiaryPaymentError(
                "Provider reference is required."
            )

        if status not in ("PENDING", "SUCCESSFUL", "FAILED"):
            raise BeneficiaryPaymentError(
                "Unsupported transfer status."
            )

        try:
            attempt = (
                PaymentAttempt.objects
                .select_for_update(of=("self",))
                .select_related(
                    "allocation",
                    "allocation__execution",
                    "allocation__execution__deposit",
                    "allocation__execution__deposit__salary_account",
                    "allocation__rule",
                    "allocation__rule__beneficiary",
                )
                .get(
                    provider=provider_name,
                    provider_reference=provider_reference,
                )
            )
        except PaymentAttempt.DoesNotExist:
            raise BeneficiaryPaymentError(
                "Payment attempt was not found."
            )

        allocation = (
            SplitAllocation.objects
            .select_for_update()
            .get(id=attempt.allocation_id)
        )

        if type(amount_minor) is not int or amount_minor != attempt.amount_minor:
            raise BeneficiaryPaymentError(
                "Provider amount does not match the payment attempt."
            )

        if currency != attempt.currency:
            raise BeneficiaryPaymentError(
                "Provider currency does not match the payment attempt."
            )

        # --------------------------------------------------
        # TERMINAL STATUS PROTECTION
        # --------------------------------------------------

        if attempt.status == PaymentAttempt.Status.SUCCESSFUL:

            if status == "SUCCESSFUL":
                return attempt

            raise BeneficiaryPaymentError(
                "A successful payment cannot be changed to another status."
            )

        if attempt.status == PaymentAttempt.Status.FAILED:

            if status == "FAILED":
                return attempt

            raise BeneficiaryPaymentError(
                "A failed payment cannot be changed to another status."
            )

        if status == "PENDING":

            attempt.status = PaymentAttempt.Status.PENDING

            attempt.save(
                update_fields=[
                    "status",
                    "updated_at",
                ]
            )

            return attempt

        deposit = allocation.execution.deposit
        salary_account = deposit.salary_account

        salary_ledger = salary_account.ledger_account

        if not salary_ledger_id_is_valid(
            salary_ledger=salary_ledger,
            salary_account=salary_account,
            currency=attempt.currency,
        ):
            raise BeneficiaryPaymentError(
                "Salary collection ledger account is invalid."
            )

        beneficiary_payable = (
            FinancialExecutionService.get_system_account(
                LedgerAccount.AccountType.BENEFICIARY_PAYABLE,
                attempt.currency,
            )
        )

        # --------------------------------------------------
        # SUCCESSFUL TRANSFER
        # --------------------------------------------------

        if status == "SUCCESSFUL":

            external_clearing = (
                FinancialExecutionService.get_system_account(
                    LedgerAccount.AccountType.EXTERNAL_CLEARING,
                    attempt.currency,
                )
            )

            LedgerService.post_transaction(
                reference=f"beneficiary-settlement-{attempt.id}",
                idempotency_key=f"beneficiary-settlement-{attempt.id}",
                transaction_type=(
                    LedgerTransaction.TransactionType.BENEFICIARY_TRANSFER
                ),
                description=(
                    f"Confirmed beneficiary payment "
                    f"{allocation.rule.beneficiary.name}"
                ),
                entries=[
                    {
                        "account_id": beneficiary_payable.id,
                        "direction": LedgerEntry.Direction.DEBIT,
                        "amount_minor": attempt.amount_minor,
                    },
                    {
                        "account_id": external_clearing.id,
                        "direction": LedgerEntry.Direction.CREDIT,
                        "amount_minor": attempt.amount_minor,
                    },
                ],
            )

            attempt.status = PaymentAttempt.Status.SUCCESSFUL
            attempt.completed_at = timezone.now()
            attempt.failure_reason = ""

            allocation.status = SplitAllocation.Status.SUCCESSFUL
            allocation.failure_reason = ""

        # --------------------------------------------------
        # DEFINITIVE TRANSFER FAILURE
        # --------------------------------------------------

        else:

            LedgerService.post_transaction(
                reference=f"beneficiary-release-{attempt.id}",
                idempotency_key=f"beneficiary-release-{attempt.id}",
                transaction_type=LedgerTransaction.TransactionType.REFUND,
                description=(
                    f"Release reserved beneficiary funds "
                    f"for {allocation.rule.beneficiary.name}"
                ),
                entries=[
                    {
                        "account_id": beneficiary_payable.id,
                        "direction": LedgerEntry.Direction.DEBIT,
                        "amount_minor": attempt.amount_minor,
                    },
                    {
                        "account_id": salary_ledger.id,
                        "direction": LedgerEntry.Direction.CREDIT,
                        "amount_minor": attempt.amount_minor,
                    },
                ],
            )

            attempt.status = PaymentAttempt.Status.FAILED
            attempt.completed_at = timezone.now()
            attempt.failure_reason = (
                "Provider confirmed that the beneficiary transfer failed."
            )

            allocation.status = SplitAllocation.Status.FAILED
            allocation.failure_reason = attempt.failure_reason

        attempt.save(
            update_fields=[
                "status",
                "completed_at",
                "failure_reason",
                "updated_at",
            ]
        )

        allocation.save(
            update_fields=[
                "status",
                "failure_reason",
            ]
        )

        BeneficiaryPaymentService._refresh_execution_status(
            allocation.execution_id
        )

        return attempt

    # --------------------------------------------------
    # REFRESH SPLIT EXECUTION STATUS
    # --------------------------------------------------

    @staticmethod
    def _refresh_execution_status(execution_id):
        """Recalculate execution status after a beneficiary payment update."""

        execution = (
            SplitExecution.objects
            .select_for_update()
            .get(id=execution_id)
        )

        allocations = list(
            SplitAllocation.objects.filter(
                execution_id=execution_id
            )
        )

        total_allocated = sum(
            allocation.amount_minor
            for allocation in allocations
            if allocation.ledger_transaction_id
        )

        pending_allocations = any(
            allocation.status == SplitAllocation.Status.PENDING
            and allocation.ledger_transaction_id is not None
            for allocation in allocations
        )

        successful_allocations = any(
            allocation.status == SplitAllocation.Status.SUCCESSFUL
            for allocation in allocations
        )

        failed_allocations = any(
            allocation.status == SplitAllocation.Status.FAILED
            for allocation in allocations
        )

        if pending_allocations:

            if successful_allocations or failed_allocations:
                execution.status = (
                    SplitExecution.Status.PARTIALLY_COMPLETED
                )
            else:
                execution.status = SplitExecution.Status.PENDING

            execution.completed_at = None

        elif failed_allocations:

            if successful_allocations:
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


# ------------------------------------------------------
# VALIDATION HELPER
# ------------------------------------------------------

def salary_ledger_id_is_valid(
    salary_ledger,
    salary_account,
    currency,
):
    """Validate the customer's salary collection ledger account."""

    return bool(
        salary_ledger
        and salary_ledger.account_type
        == LedgerAccount.AccountType.SALARY_COLLECTION
        and salary_ledger.user_id == salary_account.user_id
        and salary_ledger.currency == currency
        and salary_ledger.normal_balance
        == LedgerAccount.NormalBalance.CREDIT
        and not salary_ledger.is_system
    )
