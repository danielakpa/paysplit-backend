
"""
PaySplit — Payment Reconciliation Service.

Responsibilities:
1. Check pending transfers with their payment provider.
2. Recover unknown transfers with no provider reference only when
   the provider explicitly guarantees idempotent retries.
3. Validate provider status responses.
4. Pass confirmed outcomes to BeneficiaryPaymentService.
5. Never create a new payment attempt during reconciliation.
6. Never retry a definitively failed payment.
"""

from django.db import transaction

from finance.models import PaymentAttempt
from finance.providers.base import PaymentProviderError
from finance.providers.router import PaymentProviderRouter

from finance.services.beneficiary_payment import (
    BeneficiaryPaymentError,
    BeneficiaryPaymentService,
)


class PaymentReconciliationError(Exception):
    """Raised when a payment cannot safely be reconciled."""


class PaymentReconciliationService:

    ALLOWED_STATUS_CHECK_RESULTS = {
        "PENDING",
        "SUCCESSFUL",
        "FAILED",
        "UNKNOWN",
    }

    ALLOWED_INITIATION_RESULTS = {
        "PENDING",
        "SUCCESSFUL",
        "FAILED",
    }

    @staticmethod
    def reconcile_attempt(attempt_id):
        """
        Reconcile one beneficiary payment attempt.

        Terminal attempts are returned unchanged.

        PENDING attempts and UNKNOWN attempts with a provider reference
        are checked through the provider's status endpoint.

        UNKNOWN attempts without a provider reference may be resubmitted
        only if the provider explicitly guarantees idempotent retries.
        The original reference and idempotency key are always reused.
        """

        try:
            attempt = (
                PaymentAttempt.objects
                .select_related(
                    "allocation",
                    "allocation__rule",
                    "allocation__rule__beneficiary",
                )
                .get(id=attempt_id)
            )
        except PaymentAttempt.DoesNotExist:
            raise PaymentReconciliationError(
                "Payment attempt was not found."
            )

        # Definitive outcomes must never be resubmitted.
        if attempt.status in (
            PaymentAttempt.Status.SUCCESSFUL,
            PaymentAttempt.Status.FAILED,
        ):
            return attempt

        if attempt.status not in (
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.UNKNOWN,
        ):
            raise PaymentReconciliationError(
                "Payment attempt has an unsupported status."
            )

        provider = PaymentProviderRouter.get_provider_by_name(
            attempt.provider
        )

        # UNKNOWN attempt without a provider reference.
        if (
            attempt.status == PaymentAttempt.Status.UNKNOWN
            and not attempt.provider_reference
        ):
            return PaymentReconciliationService._recover_unknown_attempt(
                attempt,
                provider,
            )

        if not attempt.provider_reference:
            raise PaymentReconciliationError(
                "Payment attempt has no provider reference."
            )

        return PaymentReconciliationService._check_provider_status(
            attempt,
            provider,
        )

    @staticmethod
    def _recover_unknown_attempt(attempt, provider):
        """
        Resubmit an uncertain transfer using its original idempotency key.

        This is permitted only when the provider explicitly declares
        that repeated requests with the same key cannot create duplicates.
        """

        if not getattr(
            provider,
            "supports_idempotent_transfer_retries",
            False,
        ):
            raise PaymentReconciliationError(
                "Provider does not guarantee idempotent transfer retries. "
                "Manual investigation is required."
            )

        beneficiary = attempt.allocation.rule.beneficiary

        if not beneficiary:
            raise PaymentReconciliationError(
                "Payment attempt has no beneficiary."
            )

        try:
            response = provider.initiate_transfer(
                beneficiary=beneficiary,
                amount_minor=attempt.amount_minor,
                reference=attempt.reference,
                idempotency_key=attempt.idempotency_key,
            )
        except PaymentProviderError as exc:
            # A provider/network failure does not prove that the transfer
            # was rejected. Keep the attempt UNKNOWN.
            raise PaymentReconciliationError(
                "The provider could not confirm the transfer recovery."
            ) from exc

        if not isinstance(response, dict):
            raise PaymentReconciliationError(
                "Provider returned an invalid recovery response."
            )

        provider_reference = response.get("provider_reference")
        response_status = response.get("status")
        response_amount = response.get("amount_minor")
        response_currency = response.get("currency")

        if (
            not isinstance(provider_reference, str)
            or not provider_reference.strip()
        ):
            raise PaymentReconciliationError(
                "Provider did not return a valid transfer reference."
            )

        # Normalize whitespace before storing or using the reference.
        provider_reference = provider_reference.strip()

        # bool is a subclass of int in Python, so use an exact type check.
        if (
            type(response_amount) is not int
            or response_amount != attempt.amount_minor
        ):
            raise PaymentReconciliationError(
                "Provider recovery amount does not match the attempt."
            )

        if response_currency != attempt.currency:
            raise PaymentReconciliationError(
                "Provider recovery currency does not match the attempt."
            )

        if (
            not isinstance(response_status, str)
            or response_status
            not in PaymentReconciliationService.ALLOWED_INITIATION_RESULTS
        ):
            raise PaymentReconciliationError(
                "Provider returned an unsupported recovery status."
            )

        sanitized_response = {
            "status": response_status,
            "reference": attempt.reference,
            "provider_reference": provider_reference,
            "amount_minor": response_amount,
            "currency": response_currency,
            "recovered": True,
        }

        # Persist the provider reference before processing a final result.
        # The lock protects against another reconciliation request changing
        # the reference or finalizing the attempt while this request runs.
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
                raise PaymentReconciliationError(
                    "Provider returned a conflicting transfer reference."
                )

            locked_attempt.provider_reference = provider_reference
            locked_attempt.provider_response = sanitized_response

            if response_status == "PENDING":
                locked_attempt.status = PaymentAttempt.Status.PENDING

            locked_attempt.save(
                update_fields=[
                    "provider_reference",
                    "provider_response",
                    "status",
                    "updated_at",
                ]
            )

        if response_status in ("SUCCESSFUL", "FAILED"):
            try:
                BeneficiaryPaymentService.process_transfer_update(
                    provider_name=provider.provider_name,
                    provider_reference=provider_reference,
                    status=response_status,
                    amount_minor=attempt.amount_minor,
                    currency=attempt.currency,
                )
            except BeneficiaryPaymentError as exc:
                raise PaymentReconciliationError(
                    "The recovered provider result could not be processed."
                ) from exc

        return PaymentAttempt.objects.get(id=attempt.id)

    @staticmethod
    def _check_provider_status(attempt, provider):
        """Retrieve and process the provider's authoritative status."""

        try:
            response = provider.get_transfer_status(
                attempt.provider_reference
            )
        except PaymentProviderError as exc:
            # Keep the existing PENDING or UNKNOWN status.
            raise PaymentReconciliationError(
                "The provider status could not be retrieved."
            ) from exc

        if not isinstance(response, dict):
            raise PaymentReconciliationError(
                "Provider returned an invalid status response."
            )

        response_reference = response.get("provider_reference")
        response_status = response.get("status")

        if response_reference != attempt.provider_reference:
            raise PaymentReconciliationError(
                "Provider status reference does not match the attempt."
            )

        if (
            not isinstance(response_status, str)
            or response_status
            not in PaymentReconciliationService.ALLOWED_STATUS_CHECK_RESULTS
        ):
            raise PaymentReconciliationError(
                "Provider returned an unsupported transfer status."
            )

        # If the provider supplies an amount, validate its exact type/value.
        if "amount_minor" in response:
            response_amount = response["amount_minor"]

            if (
                type(response_amount) is not int
                or response_amount != attempt.amount_minor
            ):
                raise PaymentReconciliationError(
                    "Provider status amount does not match the attempt."
                )

        if (
            "currency" in response
            and response["currency"] != attempt.currency
        ):
            raise PaymentReconciliationError(
                "Provider status currency does not match the attempt."
            )

        if response_status == "UNKNOWN":
            # UNKNOWN is not proof of failure or success.
            with transaction.atomic():
                locked_attempt = (
                    PaymentAttempt.objects
                    .select_for_update()
                    .get(id=attempt.id)
                )

                if locked_attempt.status not in (
                    PaymentAttempt.Status.SUCCESSFUL,
                    PaymentAttempt.Status.FAILED,
                ):
                    locked_attempt.status = PaymentAttempt.Status.UNKNOWN
                    locked_attempt.failure_reason = (
                        "Provider could not determine the transfer status."
                    )
                    locked_attempt.save(
                        update_fields=[
                            "status",
                            "failure_reason",
                            "updated_at",
                        ]
                    )

            return PaymentAttempt.objects.get(id=attempt.id)

        try:
            BeneficiaryPaymentService.process_transfer_update(
                provider_name=provider.provider_name,
                provider_reference=attempt.provider_reference,
                status=response_status,
                amount_minor=attempt.amount_minor,
                currency=attempt.currency,
            )
        except BeneficiaryPaymentError as exc:
            raise PaymentReconciliationError(
                "Provider status could not be applied to the payment."
            ) from exc

        return PaymentAttempt.objects.get(id=attempt.id)
