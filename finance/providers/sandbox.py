"""
PaySplit — Sandbox Payment Provider.

Simulates payment provider operations for development
and automated testing.

No real money is transferred.
"""

import hashlib
import hmac
import os

from finance.providers.base import (
    PaymentProvider,
    PaymentProviderConfigurationError,
    PaymentProviderResponseError,
)


class SandboxPaymentProvider(PaymentProvider):

    provider_name = "SANDBOX"

    # Repeated transfer requests with the same key return
    # the same provider reference.
    supports_idempotent_transfer_retries = True

    # Repeated virtual-account requests with the same key
    # return the same account details.
    supports_idempotent_account_provisioning = True

    def __init__(self):
        self.webhook_secret = os.getenv(
            "PAYMENT_SANDBOX_WEBHOOK_SECRET"
        )

        if not self.webhook_secret:
            raise PaymentProviderConfigurationError(
                "Sandbox webhook secret is not configured."
            )

    # --------------------------------------------------
    # VIRTUAL ACCOUNT PROVISIONING
    # --------------------------------------------------

    def create_virtual_account(
        self,
        user,
        salary_account,
        idempotency_key,
    ):

        if not user or not user.pk:
            raise PaymentProviderResponseError(
                "A valid user is required."
            )

        if not salary_account or not salary_account.pk:
            raise PaymentProviderResponseError(
                "A valid salary account is required."
            )

        if (
            not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
        ):
            raise PaymentProviderResponseError(
                "A valid idempotency key is required."
            )

        # Derive deterministic account details from the key.
        # Repeated requests return identical account details.
        key_hash = hashlib.sha256(
            idempotency_key.encode("utf-8")
        ).hexdigest()

        account_number = (
            f"{int(key_hash[:16], 16) % 10**10:010d}"
        )

        return {
            "provider_reference": (
                f"sandbox-account-{key_hash[:40]}"
            ),
            "account_number": account_number,
            "account_name": (
                f"{user.first_name} {user.last_name}".strip()
                or user.email
            ),
            "bank_name": "PaySplit Sandbox Bank",
            "bank_code": "000000",
            "currency": salary_account.currency,
            "status": "ACTIVE",
        }

    # --------------------------------------------------
    # BENEFICIARY TRANSFERS
    # --------------------------------------------------

    def initiate_transfer(
        self,
        beneficiary,
        amount_minor,
        reference,
        idempotency_key,
    ):
        if not beneficiary or not beneficiary.pk:
            raise PaymentProviderResponseError(
                "A valid beneficiary is required."
            )

        if (
            not isinstance(amount_minor, int)
            or isinstance(amount_minor, bool)
            or amount_minor <= 0
        ):
            raise PaymentProviderResponseError(
                "Transfer amount must be a positive integer."
            )

        if (
            not isinstance(reference, str)
            or not reference.strip()
            or not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
        ):
            raise PaymentProviderResponseError(
                "Transfer reference and idempotency key are required."
            )

        reference_hash = hashlib.sha256(
            idempotency_key.encode("utf-8")
        ).hexdigest()

        provider_reference = (
            f"sandbox-transfer-{reference_hash[:40]}"
        )

        return {
            "provider_reference": provider_reference,
            "reference": reference,
            "status": "PENDING",
            "amount_minor": amount_minor,
            "currency": beneficiary.currency,
        }

    # --------------------------------------------------
    # TRANSFER STATUS
    # --------------------------------------------------

    def get_transfer_status(self, provider_reference):

        if not provider_reference:
            raise PaymentProviderResponseError(
                "Provider reference is required."
            )

        # The sandbox does not automatically settle transfers.
        # A simulated, authenticated confirmation event will
        # determine the final status.
        return {
            "provider_reference": provider_reference,
            "status": "PENDING",
        }

    # --------------------------------------------------
    # WEBHOOK SIGNATURE AUTHENTICATION
    # --------------------------------------------------

    def verify_webhook_signature(
        self,
        payload,
        signature,
    ):
        if not isinstance(payload, bytes):
            raise PaymentProviderResponseError(
                "Webhook payload must be bytes."
            )

        if not isinstance(signature, str) or not signature:
            return False

        expected_signature = hmac.new(
            self.webhook_secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()

        return hmac.compare_digest(
            expected_signature,
            signature,
        )

    # --------------------------------------------------
    # SANDBOX WEBHOOK SIGNATURE GENERATION
    # --------------------------------------------------

    def generate_webhook_signature(self, payload):

        if not isinstance(payload, bytes):
            raise PaymentProviderResponseError(
                "Webhook payload must be bytes."
            )

        return hmac.new(
            self.webhook_secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()