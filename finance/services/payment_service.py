"""
PaySplit — Payment Service.

Handles payment-provider operations that support
salary collection accounts and beneficiary payments.
"""

from django.db import transaction

from finance.models import LedgerAccount, SalaryAccount
from finance.providers.base import PaymentProviderError
from finance.providers.router import PaymentProviderRouter


class PaymentServiceError(Exception):
    """Base exception for PaySplit payment-service errors."""


class SalaryAccountProvisioningError(PaymentServiceError):
    """Raised when salary-account provisioning fails."""


class PaymentService:

    @classmethod
    def provision_salary_account(cls, user):

        if not user or not user.pk:
            raise SalaryAccountProvisioningError(
                "A valid authenticated user is required."
            )

        try:
            with transaction.atomic():

                salary_account = (
                    SalaryAccount.objects
                    .select_for_update(of=("self",))
                    .select_related("ledger_account")
                    .get(user=user)
                )

                # Prevent duplicate provisioning.
                if (
                    salary_account.provider_account_id
                    and salary_account.account_number
                    and salary_account.status == SalaryAccount.Status.ACTIVE
                ):
                    return salary_account

                if salary_account.status != SalaryAccount.Status.PENDING:
                    raise SalaryAccountProvisioningError(
                        "Only pending salary accounts can be provisioned."
                    )

                if not salary_account.ledger_account_id:
                    raise SalaryAccountProvisioningError(
                        "The salary account has no linked ledger account."
                    )

                ledger_account = salary_account.ledger_account

                if (
                    ledger_account.account_type
                    != LedgerAccount.AccountType.SALARY_COLLECTION
                ):
                    raise SalaryAccountProvisioningError(
                        "The linked ledger account is not a salary "
                        "collection account."
                    )

                if ledger_account.user_id != user.pk:
                    raise SalaryAccountProvisioningError(
                        "The salary ledger account belongs to another user."
                    )

                if ledger_account.currency != salary_account.currency:
                    raise SalaryAccountProvisioningError(
                        "Salary account and ledger currencies do not match."
                    )

                # Select provider using the user's country.
                try:
                    provider = PaymentProviderRouter.get_provider(
                        user.country
                    )
                except PaymentProviderError as exc:
                    raise SalaryAccountProvisioningError(
                        "No payment provider is available for this user."
                    ) from exc

                if not getattr(
                    provider,
                    "supports_idempotent_account_provisioning",
                    False,
                ):
                    raise SalaryAccountProvisioningError(
                        "The selected provider does not guarantee "
                        "idempotent account provisioning."
                    )

                # The same salary account always uses the same key.
                idempotency_key = (
                    f"salary-account-provisioning-{salary_account.pk}"
                )

                # Request virtual account using the stable key.
                try:
                    result = provider.create_virtual_account(
                        user=user,
                        salary_account=salary_account,
                        idempotency_key=idempotency_key,
                    )
                except PaymentProviderError as exc:
                    raise SalaryAccountProvisioningError(
                        "The payment provider could not provision "
                        "the salary account."
                    ) from exc

                if not isinstance(result, dict):
                    raise SalaryAccountProvisioningError(
                        "The provider returned an invalid account response."
                    )

                required_fields = (
                    "provider_reference",
                    "account_number",
                    "account_name",
                    "bank_name",
                    "bank_code",
                    "currency",
                    "status",
                )

                for field in required_fields:
                    if not result.get(field):
                        raise SalaryAccountProvisioningError(
                            f"Provider response is missing {field}."
                        )

                if result["currency"] != salary_account.currency:
                    raise SalaryAccountProvisioningError(
                        "Provider account currency does not match "
                        "the salary account currency."
                    )

                if result["status"] != "ACTIVE":
                    raise SalaryAccountProvisioningError(
                        "The provider did not activate the virtual account."
                    )

                if (
                    not isinstance(result["account_number"], str)
                    or not result["account_number"].isdigit()
                ):
                    raise SalaryAccountProvisioningError(
                        "Provider returned an invalid account number."
                    )

                if (
                    not isinstance(result["provider_reference"], str)
                    or not result["provider_reference"].strip()
                ):
                    raise SalaryAccountProvisioningError(
                        "Provider returned an invalid account reference."
                    )

                # Save provider account details.
                salary_account.provider = provider.provider_name
                salary_account.provider_account_id = (
                    result["provider_reference"]
                )
                salary_account.account_number = result["account_number"]
                salary_account.account_name = str(result["account_name"])
                salary_account.bank_name = str(result["bank_name"])
                salary_account.bank_code = str(result["bank_code"])
                salary_account.status = SalaryAccount.Status.ACTIVE

                salary_account.save(
                    update_fields=[
                        "provider",
                        "provider_account_id",
                        "account_number",
                        "account_name",
                        "bank_name",
                        "bank_code",
                        "status",
                    ]
                )

                return salary_account

        except SalaryAccount.DoesNotExist as exc:
            raise SalaryAccountProvisioningError(
                "This user does not have a salary collection account."
            ) from exc