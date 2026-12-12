from decimal import Decimal, ROUND_DOWN

from django.db import transaction
from django.utils import timezone

from users.models import KYCVerification

from finance.models import (
    SalaryDeposit,
    SalaryAccount,
    Wallet,
    Beneficiary,
    SplitRule,
    SplitExecution,
    SplitAllocation,
)


class SplitEngineError(Exception):
    """Raised when a salary split cannot be processed."""
    pass


class SalarySplitEngine:

    # --------------------------------------------------
    # ELIGIBILITY
    # --------------------------------------------------

    @staticmethod
    def check_eligibility(user):
        """
        Only users with approved KYC and an active salary
        account linked to a ledger account can split salary.
        """

        # Query the database directly to avoid stale
        # reverse one-to-one relationship caches.
        kyc = KYCVerification.objects.filter(
            user_id=user.id
        ).first()

        if kyc is None:
            raise SplitEngineError(
                "KYC verification is required."
            )

        if kyc.status != KYCVerification.Status.APPROVED:
            raise SplitEngineError(
                "Your KYC verification is not approved."
            )

        # Query salary account directly for the same reason.
        salary_account = SalaryAccount.objects.filter(
            user_id=user.id
        ).select_related(
            "ledger_account"
        ).first()

        if salary_account is None:
            raise SplitEngineError(
                "Salary account not found."
            )

        if salary_account.status != SalaryAccount.Status.ACTIVE:
            raise SplitEngineError(
                "Salary account is not active."
            )

        if salary_account.ledger_account_id is None:
            raise SplitEngineError(
                "Salary account has no linked ledger account."
            )

        return salary_account

    # --------------------------------------------------
    # ALLOCATION CALCULATION
    # --------------------------------------------------

    @staticmethod
    def calculate_allocations(deposit, rules):
        """
        Calculate proposed allocations without moving money.

        Percentage requests are always calculated from the original
        confirmed salary. Every rule is then checked against the funds
        remaining when that rule is evaluated. An underfunded rule is
        skipped in full and does not prevent later rules from running.
        """

        original_salary = deposit.amount_minor
        remaining = original_salary
        allocations = []

        for rule in rules:

            if not rule.is_active:
                continue

            if rule.method == SplitRule.Method.PERCENTAGE:
                requested_amount = int(
                    (
                        Decimal(original_salary)
                        * rule.percentage
                        / Decimal("100")
                    ).quantize(
                        Decimal("1"),
                        rounding=ROUND_DOWN,
                    )
                )

            elif rule.method == SplitRule.Method.FIXED:
                requested_amount = rule.amount_minor

            else:
                raise SplitEngineError(
                    "Unsupported split rule method."
                )

            if requested_amount <= 0:
                continue

            available_amount = remaining

            if requested_amount > available_amount:
                allocations.append({
                    "rule": rule,
                    "amount_minor": 0,
                    "requested_amount_minor": requested_amount,
                    "available_amount_minor": available_amount,
                    "status": SplitAllocation.Status.SKIPPED,
                    "failure_reason": "Insufficient available salary.",
                })
                continue

            allocations.append({
                "rule": rule,
                "amount_minor": requested_amount,
                "requested_amount_minor": requested_amount,
                "available_amount_minor": available_amount,
                "status": SplitAllocation.Status.PENDING,
                "failure_reason": "",
            })

            remaining -= requested_amount

        return allocations, remaining

    # --------------------------------------------------
    # PREVIEW
    # --------------------------------------------------

    @staticmethod
    @transaction.atomic
    def preview(deposit_id, user):
        """
        Preview a salary split without creating an execution
        or posting ledger transactions.
        """

        deposit = SalaryDeposit.objects.select_for_update().select_related(
            "salary_account",
            "salary_account__user",
        ).filter(
            id=deposit_id,
            salary_account__user_id=user.id,
        ).first()

        if deposit is None:
            raise SplitEngineError(
                "Salary deposit not found."
            )

        if deposit.status != SalaryDeposit.Status.CONFIRMED:
            raise SplitEngineError(
                "Only confirmed salary deposits can be split."
            )

        salary_account = SalarySplitEngine.check_eligibility(user)

        if deposit.currency != salary_account.currency:
            raise SplitEngineError(
                "Salary deposit currency does not match salary account."
            )

        if SplitExecution.objects.filter(
            deposit=deposit
        ).exists():
            raise SplitEngineError(
                "This salary deposit already has a split execution."
            )

        rules = list(
            SplitRule.objects.filter(
                user=user,
                is_active=True,
            ).select_related(
                "wallet",
                "beneficiary",
            ).order_by(
                "priority",
                "created_at",
                "id",
            )
        )

        SalarySplitEngine.validate_destinations(
            user,
            deposit,
            rules,
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                deposit,
                rules,
            )
        )

        return {
            "deposit_id": deposit.id,
            "salary_minor": deposit.amount_minor,
            "allocations": allocations,
            "remaining_minor": remaining,
        }

    # --------------------------------------------------
    # CREATE EXECUTION
    # --------------------------------------------------

    @staticmethod
    @transaction.atomic
    def create_execution(deposit_id, user):
        """
        Create a pending split execution and its allocations.

        This method does not transfer money.

        Actual financial execution will be handled separately
        through the ledger and payment provider.
        """

        deposit = SalaryDeposit.objects.select_for_update().select_related(
            "salary_account",
            "salary_account__user",
        ).filter(
            id=deposit_id,
            salary_account__user_id=user.id,
        ).first()

        if deposit is None:
            raise SplitEngineError(
                "Salary deposit not found."
            )

        if deposit.status != SalaryDeposit.Status.CONFIRMED:
            raise SplitEngineError(
                "Only confirmed salary deposits can be split."
            )

        salary_account = SalarySplitEngine.check_eligibility(user)

        if deposit.currency != salary_account.currency:
            raise SplitEngineError(
                "Salary deposit currency does not match salary account."
            )

        if SplitExecution.objects.filter(
            deposit=deposit
        ).exists():
            raise SplitEngineError(
                "This salary deposit already has a split execution."
            )

        rules = list(
            SplitRule.objects.select_for_update(
                of=("self",)
            ).filter(
                user=user,
                is_active=True,
            ).select_related(
                "wallet",
                "beneficiary",
            ).order_by(
                "priority",
                "created_at",
                "id",
            )
        )

        SalarySplitEngine.validate_destinations(
            user,
            deposit,
            rules,
        )

        allocations, remaining = (
            SalarySplitEngine.calculate_allocations(
                deposit,
                rules,
            )
        )

        execution = SplitExecution.objects.create(
            deposit=deposit,
            status=SplitExecution.Status.PENDING,
            total_salary_minor=deposit.amount_minor,
            total_allocated_minor=0,
            started_at=timezone.now(),
        )

        SplitAllocation.objects.bulk_create([
            SplitAllocation(
                execution=execution,
                rule=item["rule"],
                amount_minor=item["amount_minor"],
                requested_amount_minor=item["requested_amount_minor"],
                available_amount_minor=item["available_amount_minor"],
                status=item["status"],
                failure_reason=item["failure_reason"],
            )
            for item in allocations
        ])

        return {
            "execution": execution,
            "allocations": allocations,
            "remaining_minor": remaining,
        }

    # --------------------------------------------------
    # DESTINATION VALIDATION
    # --------------------------------------------------

    @staticmethod
    def validate_destinations(user, deposit, rules):
        """
        Validate ownership, status and currency of every
        wallet or beneficiary destination.
        """

        for rule in rules:

            if rule.user_id != user.id:
                raise SplitEngineError(
                    "A split rule does not belong to this user."
                )

            # Wallet destination.
            if rule.wallet_id:

                wallet = rule.wallet

                if wallet.user_id != user.id:
                    raise SplitEngineError(
                        "A wallet split rule has an invalid owner."
                    )

                if wallet.status != Wallet.Status.ACTIVE:
                    raise SplitEngineError(
                        "A wallet split rule has an inactive wallet."
                    )

                if wallet.currency != deposit.currency:
                    raise SplitEngineError(
                        "Wallet currency does not match salary currency."
                    )

            # Beneficiary destination.
            elif rule.beneficiary_id:

                beneficiary = rule.beneficiary

                if beneficiary.user_id != user.id:
                    raise SplitEngineError(
                        "A beneficiary split rule has an invalid owner."
                    )

                if beneficiary.status != Beneficiary.Status.VERIFIED:
                    raise SplitEngineError(
                        "A beneficiary must be verified."
                    )

                if beneficiary.currency != deposit.currency:
                    raise SplitEngineError(
                        "Beneficiary currency does not match salary currency."
                    )

            else:
                raise SplitEngineError(
                    "A split rule must have exactly one destination."
                )