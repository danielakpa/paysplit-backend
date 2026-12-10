"""Customer dashboard API for PaySplit."""

from django.db.models import Count, Q, Sum

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from finance.models import (
    Beneficiary,
    LedgerAccount,
    LedgerTransaction,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)
from finance.services.ledger import LedgerService
from finance.wallet_api import wallet_summary
from users.salary_schedule import get_salary_schedule


class CustomerDashboardView(APIView):
    """Return a read-only financial overview for the authenticated customer."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        # --------------------------------------------------
        # EXPECTED SALARY AND SPLIT DATES
        # --------------------------------------------------

        salary_schedule = get_salary_schedule(user)

        # --------------------------------------------------
        # SALARY COLLECTION ACCOUNT
        # --------------------------------------------------

        salary_account = (
            SalaryAccount.objects
            .filter(user=user)
            .select_related("ledger_account")
            .first()
        )

        salary_balance_minor = 0

        if salary_account and salary_account.ledger_account_id:
            salary_balance_minor = LedgerService.get_account_balance(
                salary_account.ledger_account_id
            )

        confirmed_deposits = SalaryDeposit.objects.filter(
            salary_account__user=user,
            status=SalaryDeposit.Status.CONFIRMED,
            ledger_transaction__isnull=False,
            ledger_transaction__status=LedgerTransaction.Status.POSTED,
        )

        salary_received_minor = (
            confirmed_deposits.aggregate(
                total=Sum("amount_minor")
            )["total"] or 0
        )

        # --------------------------------------------------
        # WALLETS
        # --------------------------------------------------

        wallets = (
            Wallet.objects
            .filter(user=user)
            .select_related("ledger_account")
            .order_by("created_at", "id")
        )

        wallet_data = [
            wallet_summary(wallet)
            for wallet in wallets
        ]

        total_wallet_balance_minor = sum(
            wallet["balance_minor"]
            for wallet in wallet_data
        )

        # --------------------------------------------------
        # BENEFICIARIES
        # --------------------------------------------------

        beneficiaries = Beneficiary.objects.filter(user=user)

        beneficiary_counts = beneficiaries.aggregate(
            total=Count("id"),
            verified=Count(
                "id",
                filter=Q(status=Beneficiary.Status.VERIFIED),
            ),
            pending=Count(
                "id",
                filter=Q(status=Beneficiary.Status.PENDING),
            ),
            disabled=Count(
                "id",
                filter=Q(status=Beneficiary.Status.DISABLED),
            ),
        )

        # --------------------------------------------------
        # SPLIT RULES
        # --------------------------------------------------

        rules = SplitRule.objects.filter(user=user)

        rule_counts = rules.aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
            inactive=Count("id", filter=Q(is_active=False)),
        )

        # --------------------------------------------------
        # SPLIT ALLOCATIONS
        # --------------------------------------------------

        allocations = SplitAllocation.objects.filter(
            execution__deposit__salary_account__user=user
        )

        allocation_summary = allocations.aggregate(
            total=Count("id"),
            successful=Count(
                "id",
                filter=Q(status=SplitAllocation.Status.SUCCESSFUL),
            ),
            pending=Count(
                "id",
                filter=Q(status=SplitAllocation.Status.PENDING),
            ),
            skipped=Count(
                "id",
                filter=Q(status=SplitAllocation.Status.SKIPPED),
            ),
            failed=Count(
                "id",
                filter=Q(status=SplitAllocation.Status.FAILED),
            ),
            successful_amount_minor=Sum(
                "amount_minor",
                filter=Q(status=SplitAllocation.Status.SUCCESSFUL),
            ),
            pending_amount_minor=Sum(
                "amount_minor",
                filter=Q(status=SplitAllocation.Status.PENDING),
            ),
        )

        allocation_summary["successful_amount_minor"] = (
            allocation_summary["successful_amount_minor"] or 0
        )
        allocation_summary["pending_amount_minor"] = (
            allocation_summary["pending_amount_minor"] or 0
        )

        # --------------------------------------------------
        # SPLIT EXECUTIONS
        # --------------------------------------------------

        execution_counts = SplitExecution.objects.filter(
            deposit__salary_account__user=user
        ).aggregate(
            total=Count("id"),
            successful=Count(
                "id",
                filter=Q(status=SplitExecution.Status.SUCCESSFUL),
            ),
            pending=Count(
                "id",
                filter=Q(status=SplitExecution.Status.PENDING),
            ),
            partially_completed=Count(
                "id",
                filter=Q(
                    status=SplitExecution.Status.PARTIALLY_COMPLETED
                ),
            ),
            failed=Count(
                "id",
                filter=Q(status=SplitExecution.Status.FAILED),
            ),
        )

        # --------------------------------------------------
        # RECENT LEDGER TRANSACTIONS
        # --------------------------------------------------

        recent_transactions = (
            LedgerTransaction.objects
            .filter(entries__account__user=user)
            .distinct()
            .order_by("-created_at", "-id")[:10]
        )

        recent_activity = []

        for ledger_transaction in recent_transactions:
            customer_entries = (
                ledger_transaction.entries
                .filter(account__user=user)
                .select_related("account")
                .order_by("id")
            )

            recent_activity.append({
                "id": ledger_transaction.id,
                "reference": ledger_transaction.reference,
                "type": ledger_transaction.transaction_type,
                "description": ledger_transaction.description,
                "status": ledger_transaction.status,
                "created_at": ledger_transaction.created_at,
                "entries": [
                    {
                        "account_name": entry.account.name,
                        "account_type": entry.account.account_type,
                        "direction": entry.direction,
                        "amount_minor": entry.amount_minor,
                        "currency": entry.account.currency,
                    }
                    for entry in customer_entries
                ],
            })

        # --------------------------------------------------
        # SALARY ACCOUNT RESPONSE
        # --------------------------------------------------

        salary_account_data = None

        if salary_account:
            salary_account_data = {
                "id": salary_account.id,
                "provider": salary_account.provider,
                "account_number": salary_account.account_number,
                "account_name": salary_account.account_name,
                "bank_name": salary_account.bank_name,
                "currency": salary_account.currency,
                "status": salary_account.status,
                "balance_minor": salary_balance_minor,
            }

        # --------------------------------------------------
        # RESPONSE
        # --------------------------------------------------

        return Response({
            "summary": {
                "salary_received_total_minor": salary_received_minor,
                "salary_account_balance_minor": salary_balance_minor,
                "total_wallet_balance_minor": total_wallet_balance_minor,
                "total_customer_funds_minor": (
                    salary_balance_minor + total_wallet_balance_minor
                ),
                "currency": (
                    salary_account.currency
                    if salary_account
                    else "NGN"
                ),
            },
            "salary_account": salary_account_data,
            "salary_schedule": salary_schedule,
            "split_schedule": {
                "next_expected_split_date": (
                    salary_schedule["next_expected_split_date"]
                ),
                "status": salary_schedule["status"],
                "is_estimate": True,
            },
            "wallets": wallet_data,
            "beneficiaries": beneficiary_counts,
            "split_rules": rule_counts,
            "allocations": allocation_summary,
            "split_executions": execution_counts,
            "recent_transactions": recent_activity,
        }, status=status.HTTP_200_OK)