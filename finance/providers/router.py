
"""
PaySplit — Payment Provider Router.

Separates salary collection from beneficiary payout providers.
"""

import os

from finance.providers.base import PaymentProviderConfigurationError
from finance.providers.sandbox import SandboxPaymentProvider
from finance.providers.paystack import PaystackPaymentProvider


class PaymentProviderRouter:

    # Salary collection remains sandboxed.
    PROVIDER_MAPPING = {
        "NG": "SANDBOX",
    }

    @classmethod
    def get_provider(cls, country):
        """Return the provider used for salary account provisioning."""

        if not isinstance(country, str) or not country.strip():
            raise PaymentProviderConfigurationError(
                "A valid customer country is required."
            )

        country = country.strip().upper()
        provider_name = cls.PROVIDER_MAPPING.get(country)

        if not provider_name:
            raise PaymentProviderConfigurationError(
                f"No payment provider is configured for {country}."
            )

        return cls.get_provider_by_name(provider_name)

    @classmethod
    def get_payout_provider(cls, country):
        """Return the provider used for beneficiary payouts."""

        if not isinstance(country, str) or not country.strip():
            raise PaymentProviderConfigurationError(
                "A valid customer country is required."
            )

        country = country.strip().upper()

        if country != "NG":
            raise PaymentProviderConfigurationError(
                f"No payout provider is configured for {country}."
            )

        provider_name = os.getenv(
            "PAYMENT_PAYOUT_PROVIDER_NG",
            "SANDBOX",
        ).strip().upper()

        return cls.get_provider_by_name(provider_name)

    @classmethod
    def get_provider_by_name(cls, provider_name):
        """Return a registered provider by its provider name."""

        if not isinstance(provider_name, str) or not provider_name.strip():
            raise PaymentProviderConfigurationError(
                "A valid provider name is required."
            )

        provider_name = provider_name.strip().upper()

        if provider_name == "SANDBOX":
            return SandboxPaymentProvider()

        if provider_name == "PAYSTACK":
            return PaystackPaymentProvider()

        raise PaymentProviderConfigurationError(
            f"Payment provider {provider_name} is not implemented."
        )
