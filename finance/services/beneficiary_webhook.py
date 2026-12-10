
"""
PaySplit — Beneficiary Transfer Webhook Service.

Authenticates and processes beneficiary transfer status updates.

Responsibilities:
1. Authenticate provider webhook signatures.
2. Normalize Paystack and sandbox webhook events.
3. Validate beneficiary transfer events.
4. Prevent duplicate webhook processing.
5. Match provider references to existing payment attempts.
6. Process transfer updates through BeneficiaryPaymentService.
7. Record reversed transfers for manual reconciliation.

This service does not write ledger entries directly.
"""

import hashlib
import json

from django.db import IntegrityError, transaction
from django.utils import timezone

from finance.models import PaymentWebhookEvent

from finance.providers.base import PaymentProviderError
from finance.providers.router import PaymentProviderRouter

from finance.services.beneficiary_payment import (
    BeneficiaryPaymentError,
    BeneficiaryPaymentService,
)


class BeneficiaryWebhookError(Exception):
    """Base exception for beneficiary webhook processing."""


class InvalidBeneficiaryWebhookError(BeneficiaryWebhookError):
    """Raised when a webhook is invalid or unauthenticated."""


class BeneficiaryWebhookProcessingError(BeneficiaryWebhookError):
    """Raised when an authenticated webhook cannot be processed."""


class BeneficiaryTransferWebhookService:

    REQUIRED_FIELDS = (
        "event_id",
        "event_type",
        "provider_reference",
        "amount_minor",
        "currency",
        "status",
    )

    EVENT_TYPE = "beneficiary.transfer.updated"

    ALLOWED_STATUSES = (
        "PENDING",
        "SUCCESSFUL",
        "FAILED",
    )

    @classmethod
    def process(cls, provider_name, raw_body, signature):
        """
        Authenticate and process a beneficiary transfer webhook.
        """

        if not isinstance(raw_body, bytes) or not raw_body:
            raise InvalidBeneficiaryWebhookError(
                "Webhook request body is invalid."
            )

        # Resolve the configured provider.
        try:
            provider = PaymentProviderRouter.get_provider_by_name(
                provider_name
            )
        except PaymentProviderError as exc:
            raise InvalidBeneficiaryWebhookError(
                "Webhook provider is not supported."
            ) from exc

        # Authenticate the exact raw request body.
        try:
            signature_valid = provider.verify_webhook_signature(
                raw_body,
                signature,
            )
        except PaymentProviderError as exc:
            raise InvalidBeneficiaryWebhookError(
                "Webhook signature could not be verified."
            ) from exc

        if not signature_valid:
            raise InvalidBeneficiaryWebhookError(
                "Webhook signature is invalid."
            )

        # Decode JSON only after signature verification.
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidBeneficiaryWebhookError(
                "Webhook body must contain valid JSON."
            ) from exc

        if not isinstance(payload, dict):
            raise InvalidBeneficiaryWebhookError(
                "Webhook payload must be a JSON object."
            )

        provider_name = provider.provider_name

        # Normalize Paystack's native event format.
        if provider_name == "PAYSTACK":
            payload = cls._normalize_paystack_payload(
                payload,
                raw_body,
            )

            # Reversed transfers are recorded separately.
            if payload is None:
                return {
                    "success": True,
                    "manual_review": True,
                    "message": (
                        "Transfer reversal recorded. "
                        "Manual reconciliation is required."
                    ),
                }

        cls._validate_payload(payload)

        # Store only normalized fields.
        safe_payload = {
            "event_id": payload["event_id"],
            "event_type": payload["event_type"],
            "provider_reference": payload["provider_reference"],
            "amount_minor": payload["amount_minor"],
            "currency": payload["currency"],
            "status": payload["status"],
        }

        # Persist the event using provider/event ID uniqueness.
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
            raise BeneficiaryWebhookProcessingError(
                "Webhook event could not be recorded."
            ) from exc

        if not created:

            # Never allow an event ID to be reused with different data.
            if (
                event.event_type != payload["event_type"]
                or event.payload != safe_payload
            ):
                raise InvalidBeneficiaryWebhookError(
                    "Webhook event identifier was reused with "
                    "different event data."
                )

            # Previously processed events must never run twice.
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

            PaymentWebhookEvent.objects.filter(
                id=event.id
            ).exclude(
                status=PaymentWebhookEvent.Status.PROCESSED
            ).update(
                status=PaymentWebhookEvent.Status.FAILED,
                processing_error=str(exc)[:255],
            )

            if isinstance(exc, BeneficiaryWebhookError):
                raise

            if isinstance(exc, BeneficiaryPaymentError):
                raise BeneficiaryWebhookProcessingError(
                    "Beneficiary transfer update could not be processed. "
                    "The webhook can be retried."
                ) from exc

            raise BeneficiaryWebhookProcessingError(
                "Beneficiary webhook processing failed."
            ) from exc

    @classmethod
    def _normalize_paystack_payload(cls, payload, raw_body):
        """
        Convert Paystack native events into PaySplit's event format.
        """

        event_type = payload.get("event")
        data = payload.get("data")

        if not isinstance(data, dict):
            raise InvalidBeneficiaryWebhookError(
                "Invalid Paystack transfer data."
            )

        supported_events = (
            "transfer.success",
            "transfer.failed",
            "transfer.reversed",
        )

        if event_type not in supported_events:
            raise InvalidBeneficiaryWebhookError(
                "Unsupported Paystack transfer event."
            )

        reference = data.get("reference")
        amount = data.get("amount")
        currency = data.get("currency")

        if (
            not isinstance(reference, str)
            or not reference.strip()
            or len(reference) > 150
        ):
            raise InvalidBeneficiaryWebhookError(
                "Invalid Paystack transfer reference."
            )

        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount <= 0
        ):
            raise InvalidBeneficiaryWebhookError(
                "Invalid Paystack transfer amount."
            )

        if currency != "NGN":
            raise InvalidBeneficiaryWebhookError(
                "Unsupported Paystack transfer currency."
            )

        # Generate a stable event ID from the exact signed body.
        event_id = hashlib.sha256(raw_body).hexdigest()

        # Reversals must not trigger normal failed-transfer processing.
        if event_type == "transfer.reversed":

            safe_payload = {
                "event_id": event_id,
                "event_type": event_type,
                "provider_reference": reference,
                "amount_minor": amount,
                "currency": currency,
                "status": "MANUAL_REVIEW",
            }

            try:
                event, created = PaymentWebhookEvent.objects.get_or_create(
                    provider="PAYSTACK",
                    event_id=event_id,
                    defaults={
                        "event_type": event_type,
                        "payload": safe_payload,
                        "signature_verified": True,
                        "status": PaymentWebhookEvent.Status.PROCESSED,
                        "processing_error": (
                            "Transfer reversed by Paystack. "
                            "Manual reconciliation required."
                        ),
                        "processed_at": timezone.now(),
                    },
                )
            except IntegrityError as exc:
                raise BeneficiaryWebhookProcessingError(
                    "Reversed transfer event could not be recorded."
                ) from exc

            if not created and (
                event.event_type != event_type
                or event.payload != safe_payload
            ):
                raise InvalidBeneficiaryWebhookError(
                    "Paystack event identifier conflict."
                )

            return None

        status_map = {
            "transfer.success": "SUCCESSFUL",
            "transfer.failed": "FAILED",
        }

        return {
            "event_id": event_id,
            "event_type": cls.EVENT_TYPE,
            "provider_reference": reference,
            "amount_minor": amount,
            "currency": currency,
            "status": status_map[event_type],
        }

    @classmethod
    def _validate_payload(cls, payload):

        for field in cls.REQUIRED_FIELDS:
            if field not in payload:
                raise InvalidBeneficiaryWebhookError(
                    f"Webhook is missing required field: {field}."
                )

        string_fields = (
            "event_id",
            "event_type",
            "provider_reference",
            "currency",
            "status",
        )

        for field in string_fields:
            value = payload[field]

            if not isinstance(value, str) or not value.strip():
                raise InvalidBeneficiaryWebhookError(
                    f"Webhook field {field} must be a non-empty string."
                )

        if len(payload["event_id"]) > 150:
            raise InvalidBeneficiaryWebhookError(
                "Webhook event ID is too long."
            )

        if len(payload["provider_reference"]) > 150:
            raise InvalidBeneficiaryWebhookError(
                "Provider transaction reference is too long."
            )

        if payload["event_type"] != cls.EVENT_TYPE:
            raise InvalidBeneficiaryWebhookError(
                "Unsupported beneficiary transfer event type."
            )

        if payload["status"] not in cls.ALLOWED_STATUSES:
            raise InvalidBeneficiaryWebhookError(
                "Unsupported beneficiary transfer status."
            )

        amount = payload["amount_minor"]

        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount <= 0
        ):
            raise InvalidBeneficiaryWebhookError(
                "Transfer amount must be a positive integer in minor units."
            )

        if payload["currency"] != "NGN":
            raise InvalidBeneficiaryWebhookError(
                "Unsupported transfer currency."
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

            # Delegate payment and ledger operations to the payment service.
            attempt = (
                BeneficiaryPaymentService.process_transfer_update(
                    provider_name=provider_name,
                    provider_reference=payload["provider_reference"],
                    status=payload["status"],
                    amount_minor=payload["amount_minor"],
                    currency=payload["currency"],
                )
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
                "payment_attempt_id": attempt.id,
                "payment_status": attempt.status,
                "message": "Beneficiary transfer webhook processed.",
            }
