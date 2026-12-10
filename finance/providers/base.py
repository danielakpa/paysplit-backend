"""
PaySplit — Payment Provider Interface.

Defines the standard contract that every payment provider
must implement.

The rest of PaySplit must depend on this interface rather
than a particular payment provider's SDK or API.
"""

from abc import ABC, abstractmethod


class PaymentProviderError(Exception):
    """Base exception for payment provider errors."""


class PaymentProviderUnavailable(PaymentProviderError):
    """Raised when a provider cannot be reached."""


class PaymentProviderConfigurationError(PaymentProviderError):
    """Raised when provider credentials or configuration are missing."""


class PaymentProviderResponseError(PaymentProviderError):
    """Raised when a provider returns an invalid response."""


class PaymentProvider(ABC):

    provider_name = None

    # --------------------------------------------------
    # VIRTUAL ACCOUNT PROVISIONING
    # --------------------------------------------------

    @abstractmethod
    def create_virtual_account(
        self,
        user,
        salary_account,
        idempotency_key,
    ):
        """
        Request a dedicated virtual salary collection account.

        The idempotency key must remain unchanged when retrying
        provisioning for the same salary account.

        Providers must use this key to prevent duplicate account
        creation where their API supports idempotency.

        Expected result:

        {
            "provider_reference": "...",
            "account_number": "...",
            "account_name": "...",
            "bank_name": "...",
            "bank_code": "...",
            "currency": "NGN",
            "status": "ACTIVE"
        }
        """
        raise NotImplementedError

    # --------------------------------------------------
    # BENEFICIARY TRANSFERS
    # --------------------------------------------------

    @abstractmethod
    def initiate_transfer(
        self,
        beneficiary,
        amount_minor,
        reference,
        idempotency_key,
    ):
        """
        Initiate an external beneficiary bank transfer.

        Expected result:

        {
            "provider_reference": "...",
            "reference": "...",
            "status": "PENDING"
        }

        A PENDING result must never be treated as success.
        """
        raise NotImplementedError

    # --------------------------------------------------
    # TRANSFER STATUS
    # --------------------------------------------------

    @abstractmethod
    def get_transfer_status(
        self,
        provider_reference,
    ):
        """
        Retrieve the authoritative status of a transfer.

        Expected statuses:

        PENDING
        SUCCESSFUL
        FAILED
        UNKNOWN
        """
        raise NotImplementedError

    # --------------------------------------------------
    # WEBHOOK AUTHENTICATION
    # --------------------------------------------------

    @abstractmethod
    def verify_webhook_signature(
        self,
        payload,
        signature,
    ):
        """
        Verify the authenticity of an incoming webhook.

        Return True only when the signature is valid.
        """
        raise NotImplementedError