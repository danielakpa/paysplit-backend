
"""
PaySplit — Finance API Views.

Handles:
1. Salary deposit webhooks.
2. Beneficiary transfer webhooks.
3. Authenticated salary split previews.
4. Secure, confirmed manual salary split execution.
"""

import hashlib
import json

from django.core import signing
from django.core.signing import BadSignature, SignatureExpired
from django.http import JsonResponse

from rest_framework import status
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)

from drf_spectacular.utils import (
    extend_schema,
    OpenApiParameter,
    OpenApiTypes,
)

from finance.models import SalaryDeposit, SplitAllocation, SplitExecution

from finance.services.salary_webhook import (
    InvalidWebhookError,
    SalaryDepositWebhookService,
    SalaryWebhookProcessingError,
)

from finance.services.beneficiary_webhook import (
    InvalidBeneficiaryWebhookError,
    BeneficiaryTransferWebhookService,
    BeneficiaryWebhookProcessingError,
)

from finance.services.split_engine import (
    SalarySplitEngine,
    SplitEngineError,
)

from finance.services.execution import (
    FinancialExecutionService,
    FinancialExecutionError,
)

from finance.schema import (
    SalarySplitPreviewResponseSerializer,
    ManualSplitRequestSerializer,
    ManualSplitResponseSerializer,
    FinanceErrorResponseSerializer,
)


# ============================================================
# CONFIRMATION SETTINGS
# ============================================================

SPLIT_CONFIRMATION_SALT = "finance.manual_salary_split_confirmation"
SPLIT_CONFIRMATION_MAX_AGE = 600


# ============================================================
# SERIALIZATION HELPERS
# ============================================================

def serialize_allocation(allocation):
    """
    Convert a split allocation into a safe API response.

    Never expose beneficiary account numbers.
    """

    rule = (
        allocation["rule"]
        if isinstance(allocation, dict)
        else allocation.rule
    )

    amount_minor = (
        allocation["amount_minor"]
        if isinstance(allocation, dict)
        else allocation.amount_minor
    )

    allocation_status = (
        allocation["status"]
        if isinstance(allocation, dict)
        else allocation.status
    )

    failure_reason = (
        allocation.get("failure_reason", "")
        if isinstance(allocation, dict)
        else allocation.failure_reason
    )

    requested_amount_minor = (
        allocation.get("requested_amount_minor")
        if isinstance(allocation, dict)
        else allocation.requested_amount_minor
    )

    available_amount_minor = (
        allocation.get("available_amount_minor")
        if isinstance(allocation, dict)
        else allocation.available_amount_minor
    )

    destination = None

    if rule.wallet_id:
        destination = {
            "type": "WALLET",
            "id": rule.wallet_id,
            "name": rule.wallet.name,
        }

    elif rule.beneficiary_id:
        destination = {
            "type": "BENEFICIARY",
            "id": rule.beneficiary_id,
            "name": rule.beneficiary.name,
            "bank_name": rule.beneficiary.bank_name,
        }

    return {
        "rule_id": rule.id,
        "method": rule.method,
        "priority": rule.priority,
        "destination": destination,
        "amount_minor": amount_minor,
        "requested_amount_minor": requested_amount_minor,
        "available_amount_minor": available_amount_minor,
        "status": allocation_status,
        "failure_reason": failure_reason,
    }


def serialize_execution(execution):
    """Convert a split execution and its allocations into JSON data."""

    allocations = (
        SplitAllocation.objects
        .filter(execution=execution)
        .select_related(
            "rule",
            "rule__wallet",
            "rule__beneficiary",
        )
        .order_by("rule__priority", "rule__created_at", "id")
    )

    return {
        "execution_id": execution.id,
        "deposit_id": execution.deposit_id,
        "status": execution.status,
        "total_salary_minor": execution.total_salary_minor,
        "total_allocated_minor": execution.total_allocated_minor,
        "remaining_minor": (
            execution.total_salary_minor
            - execution.total_allocated_minor
        ),
        "started_at": execution.started_at,
        "completed_at": execution.completed_at,
        "allocations": [
            serialize_allocation(allocation)
            for allocation in allocations
        ],
    }


def calculate_preview_fingerprint(preview):
    """
    Create a deterministic fingerprint of the proposed split.

    The fingerprint detects changes to allocation rules or amounts
    between preview and confirmation.
    """

    allocations = []

    for allocation in preview["allocations"]:
        rule = allocation["rule"]

        allocations.append({
            "rule_id": rule.id,
            "amount_minor": allocation["amount_minor"],
            "requested_amount_minor": allocation["requested_amount_minor"],
            "available_amount_minor": allocation["available_amount_minor"],
            "status": allocation["status"],
            "failure_reason": allocation.get("failure_reason", ""),
        })

    preview_data = {
        "deposit_id": preview["deposit_id"],
        "salary_minor": preview["salary_minor"],
        "remaining_minor": preview["remaining_minor"],
        "allocations": allocations,
    }

    serialized = json.dumps(
        preview_data,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def create_split_confirmation_token(preview, user):
    """Create a signed, user-specific confirmation token."""

    payload = {
        "deposit_id": preview["deposit_id"],
        "user_id": user.id,
        "preview_fingerprint": calculate_preview_fingerprint(preview),
    }

    return signing.dumps(
        payload,
        salt=SPLIT_CONFIRMATION_SALT,
        compress=True,
    )


# ============================================================
# MANUAL SALARY SPLIT PREVIEW
# ============================================================

class SalarySplitPreviewView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Salary Splitting"],
        summary="Preview a salary split",
        description=(
            "Preview how a confirmed salary deposit will be allocated "
            "according to the user's active split rules. This operation "
            "does not execute transfers. It returns a short-lived "
            "confirmation token for the manual split endpoint."
        ),
        responses={
            200: SalarySplitPreviewResponseSerializer,
            400: FinanceErrorResponseSerializer,
            404: FinanceErrorResponseSerializer,
        },
    )
    def get(self, request, deposit_id):

        try:
            preview = SalarySplitEngine.preview(
                deposit_id=deposit_id,
                user=request.user,
            )

        except SplitEngineError as exc:

            message = str(exc)

            response_status = (
                status.HTTP_404_NOT_FOUND
                if message in (
                    "Salary deposit not found.",
                    "Salary deposit was not found.",
                )
                else status.HTTP_400_BAD_REQUEST
            )

            return Response(
                {"error": message},
                status=response_status,
            )

        confirmation_token = create_split_confirmation_token(
            preview=preview,
            user=request.user,
        )

        return Response(
            {
                "success": True,
                "message": (
                    "Salary split preview generated. "
                    "Review the allocations before confirming."
                ),
                "deposit_id": preview["deposit_id"],
                "salary_minor": preview["salary_minor"],
                "allocations": [
                    serialize_allocation(allocation)
                    for allocation in preview["allocations"]
                ],
                "remaining_minor": preview["remaining_minor"],
                "currency": "NGN",
                "confirmation_token": confirmation_token,
                "confirmation_expires_in": SPLIT_CONFIRMATION_MAX_AGE,
            },
            status=status.HTTP_200_OK,
        )


# ============================================================
# MANUAL SALARY SPLIT EXECUTION
# ============================================================

class ManualSalarySplitView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Salary Splitting"],
        summary="Confirm and execute a salary split",
        description=(
            "Execute a previously previewed salary split using its "
            "confirmation token. The token is time-limited and bound "
            "to the user, deposit, and previewed allocation details. "
            "Repeated requests are handled idempotently."
        ),
        request=ManualSplitRequestSerializer,
        responses={
            200: ManualSplitResponseSerializer,
            400: FinanceErrorResponseSerializer,
            404: FinanceErrorResponseSerializer,
            409: FinanceErrorResponseSerializer,
        },
    )
    def post(self, request, deposit_id):

        confirmation_token = request.data.get("confirmation_token")

        if (
            not isinstance(confirmation_token, str)
            or not confirmation_token.strip()
        ):
            return Response(
                {
                    "error": (
                        "A valid confirmation token is required. "
                        "Preview the salary split before confirming."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            token_payload = signing.loads(
                confirmation_token,
                salt=SPLIT_CONFIRMATION_SALT,
                max_age=SPLIT_CONFIRMATION_MAX_AGE,
            )

        except SignatureExpired:
            return Response(
                {
                    "error": (
                        "The confirmation token has expired. "
                        "Generate a new preview."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        except BadSignature:
            return Response(
                {
                    "error": "The confirmation token is invalid."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            token_payload.get("deposit_id") != deposit_id
            or token_payload.get("user_id") != request.user.id
        ):
            return Response(
                {
                    "error": (
                        "The confirmation token does not belong "
                        "to this user or salary deposit."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        execution_exists = SplitExecution.objects.filter(
            deposit_id=deposit_id,
        ).exists()

        if not execution_exists:

            try:
                current_preview = SalarySplitEngine.preview(
                    deposit_id=deposit_id,
                    user=request.user,
                )

            except SplitEngineError as exc:

                message = str(exc)

                response_status = (
                    status.HTTP_404_NOT_FOUND
                    if message in (
                        "Salary deposit not found.",
                        "Salary deposit was not found.",
                    )
                    else status.HTTP_400_BAD_REQUEST
                )

                return Response(
                    {"error": message},
                    status=response_status,
                )

            current_fingerprint = calculate_preview_fingerprint(
                current_preview
            )

            if (
                current_fingerprint
                != token_payload.get("preview_fingerprint")
            ):
                return Response(
                    {
                        "error": (
                            "The salary split rules or allocations "
                            "have changed since the preview. "
                            "Generate a new preview before confirming."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

        try:
            execution = FinancialExecutionService.execute_split(
                deposit_id=deposit_id,
                user=request.user,
            )

        except FinancialExecutionError as exc:

            message = str(exc)

            response_status = (
                status.HTTP_404_NOT_FOUND
                if message in (
                    "Salary deposit not found.",
                    "Salary deposit was not found.",
                )
                else status.HTTP_400_BAD_REQUEST
            )

            return Response(
                {"error": message},
                status=response_status,
            )

        except SplitEngineError as exc:

            return Response(
                {"error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "success": True,
                "message": "Confirmed salary split processing completed.",
                "execution": serialize_execution(execution),
            },
            status=status.HTTP_200_OK,
        )


# ============================================================
# WEBHOOK SIGNATURE HELPER
# ============================================================

def get_webhook_signature(request):
    """
    Support Paystack and the existing sandbox webhook header.

    The provider service remains responsible for validating the
    signature against the raw request body.
    """

    return (
        request.headers.get("Paystack-Signature", "")
        or request.headers.get("X-Paystack-Signature", "")
        or request.headers.get("X-Webhook-Signature", "")
    )


# ============================================================
# SALARY DEPOSIT WEBHOOK
# ============================================================

@extend_schema(
    tags=["Webhooks"],
    summary="Process a salary deposit webhook",
    description=(
        "Receive and process a salary deposit notification from a "
        "payment provider. The raw JSON payload is authenticated "
        "using the provider webhook signature header before processing. "
        "Payloads larger than 64 KB are rejected. "
        "This endpoint does not require JWT authentication."
    ),
    request=OpenApiTypes.OBJECT,
    parameters=[
        OpenApiParameter(
            name="X-Webhook-Signature",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.HEADER,
            required=True,
            description="Provider-generated webhook signature.",
        ),
    ],
    responses={
        200: OpenApiTypes.OBJECT,
        400: FinanceErrorResponseSerializer,
        413: FinanceErrorResponseSerializer,
        500: FinanceErrorResponseSerializer,
    },
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def salary_deposit_webhook(request, provider):

    if len(request.body) > 65536:
        return JsonResponse(
            {
                "success": False,
                "error": "Webhook payload is too large.",
            },
            status=413,
        )

    signature = get_webhook_signature(request)

    try:
        result = SalaryDepositWebhookService.process(
            provider_name=provider,
            raw_body=request.body,
            signature=signature,
        )

        return JsonResponse(result, status=200)

    except InvalidWebhookError as exc:
        return JsonResponse(
            {
                "success": False,
                "error": str(exc),
            },
            status=400,
        )

    except SalaryWebhookProcessingError:
        return JsonResponse(
            {
                "success": False,
                "error": "Webhook processing failed. Please retry.",
            },
            status=500,
        )


# ============================================================
# BENEFICIARY TRANSFER WEBHOOK
# ============================================================

@extend_schema(
    tags=["Webhooks"],
    summary="Process a beneficiary transfer webhook",
    description=(
        "Receive and process a beneficiary transfer notification "
        "from a payment provider. The raw JSON payload is authenticated "
        "using the provider webhook signature header before processing. "
        "Payloads larger than 64 KB are rejected. "
        "This endpoint does not require JWT authentication."
    ),
    request=OpenApiTypes.OBJECT,
    parameters=[
        OpenApiParameter(
            name="X-Webhook-Signature",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.HEADER,
            required=True,
            description="Provider-generated webhook signature.",
        ),
    ],
    responses={
        200: OpenApiTypes.OBJECT,
        400: FinanceErrorResponseSerializer,
        413: FinanceErrorResponseSerializer,
        500: FinanceErrorResponseSerializer,
    },
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def beneficiary_transfer_webhook(request, provider):

    if len(request.body) > 65536:
        return JsonResponse(
            {
                "success": False,
                "error": "Webhook payload is too large.",
            },
            status=413,
        )

    signature = get_webhook_signature(request)

    try:
        result = BeneficiaryTransferWebhookService.process(
            provider_name=provider,
            raw_body=request.body,
            signature=signature,
        )

        return JsonResponse(result, status=200)

    except InvalidBeneficiaryWebhookError as exc:
        return JsonResponse(
            {
                "success": False,
                "error": str(exc),
            },
            status=400,
        )

    except BeneficiaryWebhookProcessingError:
        return JsonResponse(
            {
                "success": False,
                "error": (
                    "Beneficiary transfer processing failed. "
                    "Please retry."
                ),
            },
            status=500,
        )
