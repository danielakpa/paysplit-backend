
"""
PaySplit — Paystack Payment Provider.

Handles:
1. Bank account resolution.
2. Transfer recipient creation.
3. Beneficiary bank transfers.
4. Transfer status verification.
5. Paystack webhook signature verification.

Salary virtual-account provisioning is deliberately unsupported here.
Salary collection remains on the SANDBOX provider.
"""

import hashlib
import hmac
import os
import re
import time

import requests

from finance.providers.base import (
    PaymentProvider,
    PaymentProviderConfigurationError,
    PaymentProviderResponseError,
    PaymentProviderUnavailable,
)


class PaystackPaymentProvider(PaymentProvider):

    provider_name = "PAYSTACK"

    # Do not automatically resubmit uncertain Paystack transfers.
    supports_idempotent_transfer_retries = False
    supports_idempotent_account_provisioning = False

    REQUEST_TIMEOUT = (5, 30)

    def __init__(self):
        self.secret_key = os.getenv("PAYSTACK_SECRET_KEY")
        self.webhook_secret = os.getenv("PAYSTACK_WEBHOOK_SECRET")
        self.base_url = os.getenv(
            "PAYSTACK_BASE_URL",
            "https://api.paystack.co",
        ).rstrip("/")

        if not self.secret_key:
            raise PaymentProviderConfigurationError(
                "Paystack API credentials are not configured."
            )

        if not self.base_url.startswith("https://"):
            raise PaymentProviderConfigurationError(
                "Paystack API URL must use HTTPS."
            )

    # --------------------------------------------------
    # HTTP REQUESTS
    # --------------------------------------------------

    def _request(self, method, endpoint, params=None, data=None):
        url = f"{self.base_url}{endpoint}"

        try:
            response = requests.request(
                method=method,
                url=url,
                headers={
                    "Authorization": f"Bearer {self.secret_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                params=params,
                json=data,
                timeout=self.REQUEST_TIMEOUT,
            )

        except requests.Timeout as exc:
            raise PaymentProviderUnavailable(
                "Paystack request timed out."
            ) from exc

        except requests.RequestException as exc:
            raise PaymentProviderUnavailable(
                "Paystack could not be reached."
            ) from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise PaymentProviderResponseError(
                "Paystack returned an invalid response."
            ) from exc

        if not isinstance(result, dict):
            raise PaymentProviderResponseError(
                "Paystack returned an invalid response."
            )

        if response.status_code in (401, 403):
            raise PaymentProviderConfigurationError(
                "Paystack rejected the configured API credentials."
            )

        if response.status_code >= 500:
            raise PaymentProviderUnavailable(
                "Paystack is temporarily unavailable."
            )

        if response.status_code >= 400 or result.get("status") is not True:
            raise PaymentProviderResponseError(
                "Paystack rejected the requested operation."
            )

        return result.get("data")

    # --------------------------------------------------
    # VIRTUAL ACCOUNT PROVISIONING
    # --------------------------------------------------

    def create_virtual_account(
        self,
        user,
        salary_account,
        idempotency_key,
    ):
        raise PaymentProviderConfigurationError(
            "Paystack salary virtual-account provisioning is not enabled. "
            "Salary collection remains on the sandbox provider."
        )

    # --------------------------------------------------
    # BANK ACCOUNT RESOLUTION
    # --------------------------------------------------

    def resolve_bank_account(self, account_number, bank_code):
        """
        Resolve a Nigerian bank account before creating a recipient.

        The returned account name must be shown to the customer
        and explicitly confirmed before recipient creation.
        """

        if (
            not isinstance(account_number, str)
            or not account_number.isdigit()
            or len(account_number) != 10
        ):
            raise PaymentProviderResponseError(
                "A valid 10-digit Nigerian account number is required."
            )

        if (
            not isinstance(bank_code, str)
            or not bank_code.strip()
        ):
            raise PaymentProviderResponseError(
                "A valid bank code is required."
            )

        data = self._request(
            "GET",
            "/bank/resolve",
            params={
                "account_number": account_number,
                "bank_code": bank_code,
            },
        )

        if not isinstance(data, dict):
            raise PaymentProviderResponseError(
                "Paystack returned invalid bank account details."
            )

        resolved_number = data.get("account_number")
        account_name = data.get("account_name")

        if (
            resolved_number != account_number
            or not isinstance(account_name, str)
            or not account_name.strip()
        ):
            raise PaymentProviderResponseError(
                "Paystack could not verify the bank account."
            )

        return {
            "account_number": resolved_number,
            "account_name": account_name.strip(),
        }

    # --------------------------------------------------
    # TRANSFER RECIPIENT CREATION
    # --------------------------------------------------

    def create_transfer_recipient(
        self,
        beneficiary,
        confirmed_account_name,
    ):
        """
        Create a recipient only after the customer confirms
        the account name returned by resolve_bank_account().
        """

        if not beneficiary or not beneficiary.pk:
            raise PaymentProviderResponseError(
                "A valid beneficiary is required."
            )

        if (
            not isinstance(confirmed_account_name, str)
            or not confirmed_account_name.strip()
        ):
            raise PaymentProviderResponseError(
                "Customer account-name confirmation is required."
            )

        resolved = self.resolve_bank_account(
            beneficiary.account_number,
            beneficiary.bank_code,
        )

        if not hmac.compare_digest(
            resolved["account_name"].casefold(),
            confirmed_account_name.strip().casefold(),
        ):
            raise PaymentProviderResponseError(
                "Confirmed account name does not match the resolved name."
            )

        data = self._request(
            "POST",
            "/transferrecipient",
            data={
                "type": "nuban",
                "name": resolved["account_name"],
                "account_number": resolved["account_number"],
                "bank_code": beneficiary.bank_code,
                "currency": beneficiary.currency,
            },
        )

        if not isinstance(data, dict):
            raise PaymentProviderResponseError(
                "Paystack returned invalid recipient details."
            )

        recipient_code = data.get("recipient_code")

        if (
            not isinstance(recipient_code, str)
            or not recipient_code.strip()
        ):
            raise PaymentProviderResponseError(
                "Paystack did not return a valid recipient code."
            )

        return {
            "recipient_code": recipient_code.strip(),
            "account_name": resolved["account_name"],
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
            type(amount_minor) is not int
            or amount_minor <= 0
        ):
            raise PaymentProviderResponseError(
                "Transfer amount must be a positive integer."
            )

        if beneficiary.currency != "NGN":
            raise PaymentProviderResponseError(
                "Paystack NGN transfers require NGN beneficiaries."
            )

        if (
            not isinstance(reference, str)
            or not re.fullmatch(r"[a-z0-9_-]{16,50}", reference)
        ):
            raise PaymentProviderResponseError(
                "Transfer reference must contain 16–50 valid characters."
            )

        recipient_code = getattr(
            beneficiary,
            "paystack_recipient_code",
            "",
        )

        if not recipient_code:
            raise PaymentProviderConfigurationError(
                "This beneficiary has no confirmed Paystack transfer recipient."
            )

        data = self._request(
            "POST",
            "/transfer",
            data={
                "source": "balance",
                "amount": amount_minor,
                "recipient": recipient_code,
                "reference": reference,
                "reason": (
                    beneficiary.narration[:100]
                    if beneficiary.narration
                    else "PaySplit beneficiary payout"
                ),
                "currency": "NGN",
            },
        )

        if not isinstance(data, dict):
            raise PaymentProviderResponseError(
                "Paystack returned an invalid transfer response."
            )

        returned_reference = data.get("reference")
        provider_status = data.get("status")

        if returned_reference != reference:
            raise PaymentProviderResponseError(
                "Paystack returned a conflicting transfer reference."
            )

        status_mapping = {
            "pending": "PENDING",
            "success": "SUCCESSFUL",
            "successful": "SUCCESSFUL",
            "failed": "FAILED",
        }

        # OTP and unknown statuses must never be treated as success.
        normalized_status = status_mapping.get(
            str(provider_status).lower(),
            "UNKNOWN",
        )

        return {
            # Paystack verifies transfers using this reference.
            "provider_reference": reference,
            "reference": reference,
            "status": normalized_status,
            "amount_minor": amount_minor,
            "currency": "NGN",
        }

    # --------------------------------------------------
    # TRANSFER STATUS
    # --------------------------------------------------

    def get_transfer_status(self, provider_reference):
        if (
            not isinstance(provider_reference, str)
            or not provider_reference.strip()
        ):
            raise PaymentProviderResponseError(
                "Transfer reference is required."
            )

        data = self._request(
            "GET",
            f"/transfer/verify/{provider_reference}",
        )

        if not isinstance(data, dict):
            raise PaymentProviderResponseError(
                "Paystack returned an invalid transfer status."
            )

        returned_reference = data.get("reference")

        if returned_reference != provider_reference:
            raise PaymentProviderResponseError(
                "Paystack returned a conflicting transfer reference."
            )

        provider_status = str(data.get("status", "")).lower()

        status_mapping = {
            "pending": "PENDING",
            "success": "SUCCESSFUL",
            "successful": "SUCCESSFUL",
            "failed": "FAILED",
        }

        result = {
            "provider_reference": provider_reference,
            "status": status_mapping.get(
                provider_status,
                "UNKNOWN",
            ),
        }

        amount = data.get("amount")

        if type(amount) is int:
            result["amount_minor"] = amount

        currency = data.get("currency")

        if isinstance(currency, str):
            result["currency"] = currency

        return result

    # --------------------------------------------------
    # WEBHOOK SIGNATURE AUTHENTICATION
    # --------------------------------------------------

    def verify_webhook_signature(self, payload, signature):
        if not isinstance(payload, bytes):
            raise PaymentProviderResponseError(
                "Webhook payload must be bytes."
            )

        if not isinstance(signature, str) or not signature:
            return False

        # New Paystack timestamped signing-secret format.
        if signature.startswith("t="):
            if not self.webhook_secret:
                return False

            timestamp = None
            signatures = []

            for item in signature.split(","):
                item = item.strip()

                if item.startswith("t="):
                    timestamp = item[2:]

                elif item.startswith("v1="):
                    value = item[3:]

                    if ":" not in value:
                        continue

                    _, digest = value.split(":", 1)

                    if re.fullmatch(r"[0-9a-f]{128}", digest):
                        signatures.append(digest)

            if not timestamp or not timestamp.isdigit():
                return False

            if abs(time.time() - int(timestamp)) > 300:
                return False

            if not signatures:
                return False

            signed_payload = (
                timestamp.encode("ascii")
                + b"."
                + payload
            )

            expected = hmac.new(
                self.webhook_secret.encode("utf-8"),
                signed_payload,
                hashlib.sha512,
            ).hexdigest()

            return any(
                hmac.compare_digest(expected, received)
                for received in signatures
            )

        # Legacy X-Paystack-Signature format.
        if re.fullmatch(r"[0-9a-f]{128}", signature):
            expected = hmac.new(
                self.secret_key.encode("utf-8"),
                payload,
                hashlib.sha512,
            ).hexdigest()

            return hmac.compare_digest(expected, signature)

        return False
