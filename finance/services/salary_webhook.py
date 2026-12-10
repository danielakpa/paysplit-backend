"""
PaySplit — Salary Deposit Webhook Service.

Authenticates and processes confirmed salary deposit events.

Responsibilities:
1. Authenticate provider webhook signatures.
2. Validate normalized sandbox deposit events.
3. Prevent duplicate webhook processing.
4. Create confirmed salary deposits idempotently.
5. Execute confirmed deposits through the existing financial
   execution service.

This service does not write ledger entries directly.
"""

import json

from django.db import IntegrityError, transaction
from django.utils import timezone

from finance.models import (
    PaymentWebhookEvent,
    SalaryAccount,
    SalaryDeposit,
)
from finance.providers.base import PaymentProviderError
from finance.providers.router import PaymentProviderRouter
from finance.services.execution import (
    FinancialExecutionError,
    FinancialExecutionService,
)


class SalaryWebhookError(Exception):
    """Base exception for salary webhook processing."""


class InvalidWebhookError(SalaryWebhookError):
    """Raised when a webhook is invalid or unauthenticated."""


class SalaryWebhookProcessingError(SalaryWebhookError):
    """Raised when an authenticated webhook cannot be processed."""


class SalaryDepositWebhookService:

    REQUIRED_FIELDS = (
        "event_id",
        "event_type",
        "account_reference",
        "provider_reference",
        "amount_minor",
        "currency",
        "status",
    )

    EVENT_TYPE = "salary.deposit.confirmed"
    SUCCESS_STATUS = "SUCCESSFUL"

    @classmethod
    def process(cls, provider_name, raw_body, signature):
        """
        Authenticate and process a salary deposit webhook.

        Args:
            provider_name: Registered provider name.
            raw_body: Exact raw HTTP request body as bytes.
            signature: Provider signature from the request header.

        Returns:
            Dictionary describing the processing result.
        """

        if not isinstance(raw_body, bytes) or not raw_body:
            raise InvalidWebhookError(
                "Webhook request body is invalid."
            )

        try:
            provider = PaymentProviderRouter.get_provider_by_name(
                provider_name
            )
        except PaymentProviderError as exc:
            raise InvalidWebhookError(
                "Webhook provider is not supported."
            ) from exc

        try:
            signature_valid = provider.verify_webhook_signature(
                raw_body,
                signature,
            )
        except PaymentProviderError as exc:
            raise InvalidWebhookError(
                "Webhook signature could not be verified."
            ) from exc

        if not signature_valid:
            raise InvalidWebhookError(
                "Webhook signature is invalid."
            )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidWebhookError(
                "Webhook body must contain valid JSON."
            ) from exc

        if not isinstance(payload, dict):
            raise InvalidWebhookError(
                "Webhook payload must be a JSON object."
            )

        cls._validate_payload(payload)

        provider_name = provider.provider_name

        # Store only normalized fields, not the entire provider payload.
        safe_payload = {
            "event_id": payload["event_id"],
            "event_type": payload["event_type"],
            "account_reference": payload["account_reference"],
            "provider_reference": payload["provider_reference"],
            "amount_minor": payload["amount_minor"],
            "currency": payload["currency"],
            "status": payload["status"],
        }

        # Create or retrieve the unique webhook event.
        try:
            event, created = PaymentWebhookEvent.objects.get_or_create(
                provider=provider_name,
                event_id=payload["event_id"],
                defaults={
                    "event_type": payload["event_type"],
                    "payload": safe_payload,
                    "signature_verified": True,
                    "status": PaymentWebhookEvent.Status.RECEIVED,
                },
            )
        except IntegrityError as exc:
            raise SalaryWebhookProcessingError(
                "Webhook event could not be recorded."
            ) from exc

        if not created:
            if (
                event.event_type != payload["event_type"]
                or event.payload != safe_payload
            ):
                raise InvalidWebhookError(
                    "Webhook event identifier was reused with "
                    "different event data."
                )

            if event.status == PaymentWebhookEvent.Status.PROCESSED:
                return {
                    "success": True,
                    "duplicate": True,
                    "message": "Webhook event was already processed.",
                }

        try:
            return cls._process_event(
                event_id=event.id,
                provider_name=provider_name,
                payload=payload,
            )

        except Exception as exc:
            # The processing transaction rolls back before this update.
            PaymentWebhookEvent.objects.filter(
                id=event.id
            ).exclude(
                status=PaymentWebhookEvent.Status.PROCESSED
            ).update(
                status=PaymentWebhookEvent.Status.FAILED,
                processing_error=str(exc)[:255],
            )

            if isinstance(exc, SalaryWebhookError):
                raise

            if isinstance(exc, FinancialExecutionError):
                raise SalaryWebhookProcessingError(
                    "Financial execution could not be completed. "
                    "The webhook can be retried."
                ) from exc

            raise SalaryWebhookProcessingError(
                "Salary deposit webhook processing failed."
            ) from exc

    @classmethod
    def _validate_payload(cls, payload):

        for field in cls.REQUIRED_FIELDS:
            if field not in payload:
                raise InvalidWebhookError(
                    f"Webhook is missing required field: {field}."
                )

        string_fields = (
            "event_id",
            "event_type",
            "account_reference",
            "provider_reference",
            "currency",
            "status",
        )

        for field in string_fields:
            value = payload[field]

            if not isinstance(value, str) or not value.strip():
                raise InvalidWebhookError(
                    f"Webhook field {field} must be a non-empty string."
                )

        if len(payload["event_id"]) > 150:
            raise InvalidWebhookError("Webhook event ID is too long.")

        if len(payload["provider_reference"]) > 150:
            raise InvalidWebhookError(
                "Provider transaction reference is too long."
            )

        if payload["event_type"] != cls.EVENT_TYPE:
            raise InvalidWebhookError(
                "Unsupported salary deposit event type."
            )

        if payload["status"] != cls.SUCCESS_STATUS:
            raise InvalidWebhookError(
                "Only successful salary deposits can be confirmed."
            )

        amount = payload["amount_minor"]

        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount <= 0
        ):
            raise InvalidWebhookError(
                "Deposit amount must be a positive integer in minor units."
            )

        if payload["currency"] != "NGN":
            raise InvalidWebhookError(
                "Unsupported deposit currency."
            )

    @classmethod
    def _process_event(
        cls,
        event_id,
        provider_name,
        payload,
    ):

        with transaction.atomic():

            event = (
                PaymentWebhookEvent.objects
                .select_for_update()
                .get(id=event_id)
            )

            if event.status == PaymentWebhookEvent.Status.PROCESSED:
                return {
                    "success": True,
                    "duplicate": True,
                    "message": "Webhook event was already processed.",
                }

            event.status = PaymentWebhookEvent.Status.PROCESSING
            event.processing_error = ""
            event.save(
                update_fields=[
                    "status",
                    "processing_error",
                ]
            )

            # Find and lock the customer's virtual salary account.
            try:
                salary_account = (
                    SalaryAccount.objects
                    .select_for_update(of=("self",))
                    .get(
                        provider=provider_name,
                        provider_account_id=payload["account_reference"],
                    )
                )
            except SalaryAccount.DoesNotExist as exc:
                raise SalaryWebhookProcessingError(
                    "The referenced salary account was not found."
                ) from exc

            if salary_account.status != SalaryAccount.Status.ACTIVE:
                raise SalaryWebhookProcessingError(
                    "The referenced salary account is not active."
                )

            if salary_account.currency != payload["currency"]:
                raise SalaryWebhookProcessingError(
                    "Deposit currency does not match salary account."
                )

            now = timezone.now()

            # Provider transaction references are unique per provider.
            deposit, deposit_created = SalaryDeposit.objects.get_or_create(
                provider=provider_name,
                provider_reference=payload["provider_reference"],
                defaults={
                    "salary_account": salary_account,
                    "amount_minor": payload["amount_minor"],
                    "currency": payload["currency"],
                    "status": SalaryDeposit.Status.CONFIRMED,
                    "received_at": now,
                    "confirmed_at": now,
                },
            )

            # Never silently associate an existing provider reference
            # with a different account, amount, or currency.
            if (
                deposit.salary_account_id != salary_account.id
                or deposit.amount_minor != payload["amount_minor"]
                or deposit.currency != payload["currency"]
            ):
                raise SalaryWebhookProcessingError(
                    "Provider transaction reference conflicts "
                    "with an existing deposit."
                )

            if deposit.status == SalaryDeposit.Status.FAILED:
                raise SalaryWebhookProcessingError(
                    "A previously failed deposit cannot be confirmed "
                    "automatically."
                )

            if deposit.status == SalaryDeposit.Status.PENDING:
                deposit.status = SalaryDeposit.Status.CONFIRMED
                deposit.confirmed_at = now

                if not deposit.received_at:
                    deposit.received_at = now

                deposit.save(
                    update_fields=[
                        "status",
                        "confirmed_at",
                        "received_at",
                        "updated_at",
                    ]
                )

            # Existing Feature 10 flow handles ledger posting and splitting.
            execution = FinancialExecutionService.execute_split(
                deposit.id,
                salary_account.user,
            )

            event.status = PaymentWebhookEvent.Status.PROCESSED
            event.processing_error = ""
            event.processed_at = timezone.now()
            event.save(
                update_fields=[
                    "status",
                    "processing_error",
                    "processed_at",
                ]
            )

            return {
                "success": True,
                "duplicate": False,
                "deposit_id": deposit.id,
                "deposit_created": deposit_created,
                "execution_id": execution.id,
                "execution_status": execution.status,
                "message": "Salary deposit webhook processed.",
            }