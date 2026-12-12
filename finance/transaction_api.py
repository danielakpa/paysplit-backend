import csv
from datetime import datetime, time
from io import StringIO

from django.db.models import Prefetch
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date

from rest_framework import status
from rest_framework.authentication import (
    get_authorization_header,
)
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from finance.models import (
    LedgerEntry,
    LedgerTransaction,
    PaymentAttempt,
    SplitAllocation,
)


class TransactionPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


def _customer_entries(transaction, user):
    return transaction.entries.filter(
        account__user=user,
    ).select_related("account").order_by("id")


def _date_filters(request):
    start_value = request.query_params.get("start_date")
    end_value = request.query_params.get("end_date")

    start_date = parse_date(start_value) if start_value else None
    end_date = parse_date(end_value) if end_value else None

    if start_value and start_date is None:
        raise ValidationError({
            "start_date": "Use YYYY-MM-DD format."
        })

    if end_value and end_date is None:
        raise ValidationError({
            "end_date": "Use YYYY-MM-DD format."
        })

    if start_date and end_date and start_date > end_date:
        raise ValidationError({
            "end_date": "End date cannot be earlier than start date."
        })

    start_datetime = None
    end_datetime = None

    if start_date:
        start_datetime = timezone.make_aware(
            datetime.combine(start_date, time.min)
        )

    if end_date:
        end_datetime = timezone.make_aware(
            datetime.combine(end_date, time.max)
        )

    return start_datetime, end_datetime


def _within_dates(created_at, start_datetime, end_datetime):
    if start_datetime and created_at < start_datetime:
        return False

    if end_datetime and created_at > end_datetime:
        return False

    return True


def _ledger_transaction_data(transaction, user):
    entries = _customer_entries(transaction, user)

    entry_data = [
        {
            "account_id": entry.account_id,
            "account_name": entry.account.name,
            "account_type": entry.account.account_type,
            "direction": entry.direction,
            "amount_minor": entry.amount_minor,
            "currency": entry.account.currency,
        }
        for entry in entries
    ]

    amount_minor = sum(
        entry["amount_minor"] for entry in entry_data
    )

    currency = (
        entry_data[0]["currency"] if entry_data else None
    )

    return {
        "id": transaction.id,
        "record_type": "LEDGER_TRANSACTION",
        "reference": transaction.reference,
        "type": transaction.transaction_type,
        "type_display": transaction.get_transaction_type_display(),
        "status": transaction.status,
        "description": transaction.description,
        "amount_minor": amount_minor,
        "currency": currency,
        "created_at": transaction.created_at,
        "entries": entry_data,
    }


def _payment_attempt_data(attempt):
    allocation = attempt.allocation
    execution = allocation.execution
    deposit = execution.deposit
    rule = allocation.rule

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
        }

    return {
        "id": attempt.id,
        "record_type": "PAYMENT_ATTEMPT",
        "reference": attempt.reference,
        "type": "BENEFICIARY_TRANSFER_ATTEMPT",
        "status": attempt.status,
        "description": "Beneficiary transfer payment attempt",
        "amount_minor": attempt.amount_minor,
        "currency": attempt.currency,
        "created_at": attempt.created_at,
        "failure_reason": attempt.failure_reason,
        "provider": attempt.provider,
        "provider_reference": attempt.provider_reference,
        "attempt_number": attempt.attempt_number,
        "deposit_id": deposit.id,
        "allocation_id": allocation.id,
        "destination": destination,
    }


def _skipped_allocation_data(allocation):
    deposit = allocation.execution.deposit
    rule = allocation.rule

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
        }

    return {
        "id": allocation.id,
        "record_type": "SPLIT_ALLOCATION",
        "reference": f"skipped-allocation-{allocation.id}",
        "type": "SKIPPED_ALLOCATION",
        "status": allocation.status,
        "description": "Split allocation was skipped",
        "amount_minor": allocation.amount_minor,
        "requested_amount_minor": allocation.requested_amount_minor,
        "available_amount_minor": allocation.available_amount_minor,
        "currency": deposit.currency,
        "created_at": allocation.created_at,
        "failure_reason": allocation.failure_reason,
        "deposit_id": deposit.id,
        "allocation_id": allocation.id,
        "destination": destination,
    }


def _customer_ledger_queryset(user):
    return (
        LedgerTransaction.objects
        .filter(entries__account__user=user)
        .distinct()
        .prefetch_related(
            Prefetch(
                "entries",
                queryset=LedgerEntry.objects.select_related("account"),
            )
        )
        .order_by("-created_at", "-id")
    )


def _build_transaction_history(user, request):
    start_datetime, end_datetime = _date_filters(request)

    ledger_transactions = _customer_ledger_queryset(user)

    payment_attempts = (
        PaymentAttempt.objects
        .filter(
            allocation__execution__deposit__salary_account__user=user,
            status__in=[
                PaymentAttempt.Status.PENDING,
                PaymentAttempt.Status.UNKNOWN,
                PaymentAttempt.Status.FAILED,
            ],
        )
        .select_related(
            "allocation__execution__deposit",
            "allocation__rule__wallet",
            "allocation__rule__beneficiary",
        )
    )

    skipped_allocations = (
        SplitAllocation.objects
        .filter(
            execution__deposit__salary_account__user=user,
            status=SplitAllocation.Status.SKIPPED,
        )
        .select_related(
            "execution__deposit",
            "rule__wallet",
            "rule__beneficiary",
        )
    )

    rows = []

    for transaction in ledger_transactions:
        if _within_dates(
            transaction.created_at,
            start_datetime,
            end_datetime,
        ):
            rows.append(
                _ledger_transaction_data(transaction, user)
            )

    for attempt in payment_attempts:
        if _within_dates(
            attempt.created_at,
            start_datetime,
            end_datetime,
        ):
            rows.append(_payment_attempt_data(attempt))

    for allocation in skipped_allocations:
        if _within_dates(
            allocation.created_at,
            start_datetime,
            end_datetime,
        ):
            rows.append(
                _skipped_allocation_data(allocation)
            )

    type_filter = request.query_params.get("type")
    status_filter = request.query_params.get("status")

    if type_filter:
        rows = [
            row for row in rows
            if row["type"] == type_filter
        ]

    if status_filter:
        rows = [
            row for row in rows
            if row["status"] == status_filter
        ]

    rows.sort(
        key=lambda row: (
            row["created_at"],
            row["id"],
        ),
        reverse=True,
    )

    return rows


class CustomerTransactionListView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = _build_transaction_history(
            request.user,
            request,
        )

        paginator = TransactionPagination()
        page = paginator.paginate_queryset(rows, request)

        return paginator.get_paginated_response(page)


class CustomerTransactionDetailView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, transaction_id):
        transaction = get_object_or_404(
            _customer_ledger_queryset(request.user),
            id=transaction_id,
        )

        return Response(
            _ledger_transaction_data(
                transaction,
                request.user,
            )
        )


class CustomerTransactionReceiptView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, transaction_id):
        transaction = get_object_or_404(
            _customer_ledger_queryset(request.user),
            id=transaction_id,
        )

        data = _ledger_transaction_data(
            transaction,
            request.user,
        )

        receipt = {
            "receipt_number": transaction.reference,
            "transaction_id": transaction.id,
            "transaction_type": transaction.transaction_type,
            "transaction_type_display": (
                transaction.get_transaction_type_display()
            ),
            "status": transaction.status,
            "description": transaction.description,
            "amount_minor": data["amount_minor"],
            "currency": data["currency"],
            "issued_at": transaction.created_at,
            "entries": data["entries"],
        }

        return Response(receipt)


class CustomerStatementView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        start_datetime, end_datetime = _date_filters(request)

        transactions = _customer_ledger_queryset(
            request.user
        )

        output = StringIO()
        writer = csv.writer(output)

        writer.writerow([
            "transaction_id",
            "reference",
            "transaction_type",
            "transaction_status",
            "description",
            "account_id",
            "account_name",
            "account_type",
            "direction",
            "amount_minor",
            "currency",
            "created_at",
        ])

        for transaction in transactions:
            if not _within_dates(
                transaction.created_at,
                start_datetime,
                end_datetime,
            ):
                continue

            for entry in _customer_entries(
                transaction,
                request.user,
            ):
                writer.writerow([
                    transaction.id,
                    transaction.reference,
                    transaction.transaction_type,
                    transaction.status,
                    transaction.description,
                    entry.account_id,
                    entry.account.name,
                    entry.account.account_type,
                    entry.direction,
                    entry.amount_minor,
                    entry.account.currency,
                    transaction.created_at.isoformat(),
                ])

        response = HttpResponse(
            output.getvalue(),
            content_type="text/csv; charset=utf-8",
        )
        response["Content-Disposition"] = (
            'attachment; filename="paysplit-statement.csv"'
        )

        return response