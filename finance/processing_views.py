
"""
PaySplit — Manual Salary Processing API.

Provides:
1. Authenticated salary split preview.
2. Authenticated manual salary split execution.

All financial processing is delegated to existing services.
"""

from rest_framework import status
from rest_framework.authentication import BasicAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from finance.models import (
    SplitAllocation,
    SplitExecution,
)
from finance.services.split_engine import (
    SalarySplitEngine,
    SplitEngineError,
)
from finance.services.execution import (
    FinancialExecutionService,
    FinancialExecutionError,
)


def get_destination(rule):
    """Return a safe description of an allocation destination."""

    if rule.wallet_id:
        return {
            "type": "wallet",
            "name": rule.wallet.name,
        }

    if rule.beneficiary_id:
        return {
            "type": "beneficiary",
            "name": rule.beneficiary.name,
        }

    return {
        "type": "unknown",
        "name": None,
    }


def serialize_preview_allocation(allocation):
    """Convert a calculated allocation into API-friendly data."""

    rule = allocation["rule"]

    return {
        "rule_id": rule.id,
        "priority": rule.priority,
        "method": rule.method,
        "destination": get_destination(rule),
        "amount_minor": allocation["amount_minor"],
        "status": allocation["status"],
        "failure_reason": allocation["failure_reason"],
    }


def serialize_execution_allocation(allocation):
    """Convert a saved allocation into API-friendly data."""

    return {
        "allocation_id": allocation.id,
        "rule_id": allocation.rule_id,
        "destination": get_destination(allocation.rule),
        "amount_minor": allocation.amount_minor,
        "status": allocation.status,
        "failure_reason": allocation.failure_reason,
        "ledger_transaction_id": allocation.ledger_transaction_id,
    }


class SplitPreviewView(APIView):
    """
    Preview the proposed salary allocations.

    This endpoint does not:
    - Create a SplitExecution.
    - Post a salary deposit.
    - Transfer money.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, deposit_id):

        try:
            result = SalarySplitEngine.preview(
                deposit_id=deposit_id,
                user=request.user,
            )

        except SplitEngineError as exc:
            message = str(exc)

            if message == "Salary deposit not found.":
                response_status = status.HTTP_404_NOT_FOUND

            elif "already has a split execution" in message:
                response_status = status.HTTP_409_CONFLICT

            else:
                response_status = status.HTTP_400_BAD_REQUEST

            return Response(
                {"error": message},
                status=response_status,
            )

        allocations = [
            serialize_preview_allocation(allocation)
            for allocation in result["allocations"]
        ]

        return Response(
            {
                "message": "Salary split preview generated.",
                "deposit_id": result["deposit_id"],
                "salary_minor": result["salary_minor"],
                "allocations": allocations,
                "remaining_minor": result["remaining_minor"],
                "currency": "NGN",
            },
            status=status.HTTP_200_OK,
        )


class RunSplitView(APIView):
    """
    Manually execute a confirmed salary deposit.

    Uses FinancialExecutionService so manual execution and
    automatic webhook execution share the same financial logic.

    Repeated requests reuse the existing execution. Completed
    ledger allocations are not posted a second time.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, deposit_id):

        try:
            execution = FinancialExecutionService.execute_split(
                deposit_id=deposit_id,
                user=request.user,
            )

        except FinancialExecutionError as exc:
            message = str(exc)

            if message in (
                "Salary deposit was not found.",
                "Salary deposit not found.",
            ):
                response_status = status.HTTP_404_NOT_FOUND
            else:
                response_status = status.HTTP_400_BAD_REQUEST

            return Response(
                {"error": message},
                status=response_status,
            )

        allocations = list(
            SplitAllocation.objects.filter(
                execution=execution,
            ).select_related(
                "rule",
                "rule__wallet",
                "rule__beneficiary",
            ).order_by("id")
        )

        serialized_allocations = [
            serialize_execution_allocation(allocation)
            for allocation in allocations
        ]

        return Response(
            {
                "message": "Salary split processing completed.",
                "execution_id": execution.id,
                "deposit_id": execution.deposit_id,
                "status": execution.status,
                "total_salary_minor": execution.total_salary_minor,
                "total_allocated_minor": (
                    execution.total_allocated_minor
                ),
                "allocations": serialized_allocations,
            },
            status=status.HTTP_200_OK,
        )
