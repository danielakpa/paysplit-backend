"""
PaySplit — Admin Sandbox Salary Pay-in Service.

Initiates an administrator-authorized NGN sandbox salary deposit
through the authenticated salary webhook processing pipeline.

This service never transfers real money and never writes ledger
entries directly.
"""

import json
import uuid

from finance.models import (
    SalaryAccount,
    SalaryDeposit,
    SplitExecution,
)
from finance.providers.base import PaymentProviderError
from finance.providers.router import PaymentProviderRouter
from finance.services.salary_webhook import (
    SalaryDepositWebhookService,
    SalaryWebhookError,
)
from users.models import KYCVerification


class SandboxSalaryPayInError(Exception):
    """Raised when an admin sandbox salary pay-in cannot proceed."""


class SandboxSalaryPayInService:
    PROVIDER_NAME = "SANDBOX"
    CURRENCY = "NGN"

    @classmethod
    def initiate(
        cls,
        salary_account_id,
        amount_minor,
        initiated_by,
        request_id,
    ):
        """
        Initiate a signed sandbox salary deposit.

        request_id must be a UUID generated when the admin form
        is opened. Reusing it with the same amount is idempotent.
        """

        if (
            not isinstance(amount_minor, int)
            or isinstance(amount_minor, bool)
            or amount_minor <= 0
        ):
            raise SandboxSalaryPayInError(
                "Amount must be a positive integer in kobo."
            )

        if (
            not initiated_by
            or not initiated_by.is_authenticated
            or not initiated_by.is_staff
            or not initiated_by.has_perm("finance.add_salarydeposit")
        ):
            raise SandboxSalaryPayInError(
                "You are not authorized to initiate sandbox pay-ins."
            )

        try:
            request_uuid = uuid.UUID(str(request_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise SandboxSalaryPayInError(
                "The pay-in request identifier is invalid."
            ) from exc

        try:
            salary_account = (
                SalaryAccount.objects
                .select_related("user", "ledger_account")
                .get(pk=salary_account_id)
            )
        except SalaryAccount.DoesNotExist as exc:
            raise SandboxSalaryPayInError(
                "The salary account does not exist."
            ) from exc

        if salary_account.provider != cls.PROVIDER_NAME:
            raise SandboxSalaryPayInError(
                "Admin salary pay-ins are restricted to the sandbox provider."
            )

        if salary_account.user.country != "NG":
            raise SandboxSalaryPayInError(
                "Sandbox salary pay-ins are only enabled for Nigerian accounts."
            )

        if salary_account.currency != cls.CURRENCY:
            raise SandboxSalaryPayInError(
                "Sandbox salary pay-ins only support NGN."
            )

        if salary_account.status != SalaryAccount.Status.ACTIVE:
            raise SandboxSalaryPayInError(
                "The salary account must be active."
            )

        if not salary_account.provider_account_id:
            raise SandboxSalaryPayInError(
                "The salary account has no provider account reference."
            )

        if not salary_account.ledger_account_id:
            raise SandboxSalaryPayInError(
                "The salary account has no linked ledger account."
            )

        if not KYCVerification.objects.filter(
            user=salary_account.user,
            status=KYCVerification.Status.APPROVED,
        ).exists():
            raise SandboxSalaryPayInError(
                "The customer must have approved KYC before receiving a pay-in."
            )

        request_reference = request_uuid.hex
        provider_reference = (
            f"sandbox-admin-deposit-{request_reference}"
        )

        try:
            provider = PaymentProviderRouter.get_provider_by_name(
                cls.PROVIDER_NAME
            )

            if not callable(
                getattr(provider, "generate_webhook_signature", None)
            ):
                raise SandboxSalaryPayInError(
                    "The sandbox provider cannot generate webhook signatures."
                )

            payload = {
                "event_id": f"admin-sandbox-salary-{request_reference}",
                "event_type": SalaryDepositWebhookService.EVENT_TYPE,
                "account_reference": salary_account.provider_account_id,
                "provider_reference": provider_reference,
                "amount_minor": amount_minor,
                "currency": cls.CURRENCY,
                "status": SalaryDepositWebhookService.SUCCESS_STATUS,
            }

            raw_body = json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")

            signature = provider.generate_webhook_signature(raw_body)

            # Use the existing authenticated webhook pipeline.
            result = SalaryDepositWebhookService.process(
                provider_name=cls.PROVIDER_NAME,
                raw_body=raw_body,
                signature=signature,
            )

        except SalaryWebhookError as exc:
            raise SandboxSalaryPayInError(
                "The sandbox salary deposit could not be processed."
            ) from exc

        except PaymentProviderError as exc:
            raise SandboxSalaryPayInError(
                "The sandbox payment provider is unavailable."
            ) from exc

        if not result.get("success"):
            raise SandboxSalaryPayInError(
                "The sandbox provider did not confirm the salary deposit."
            )

        # A previously processed webhook returns a duplicate response.
        # Recover its existing records so the admin page can display
        # the original result without creating another deposit.
        if result.get("duplicate") and not result.get("deposit_id"):
            try:
                deposit = SalaryDeposit.objects.get(
                    provider=cls.PROVIDER_NAME,
                    provider_reference=provider_reference,
                )
            except SalaryDeposit.DoesNotExist as exc:
                raise SandboxSalaryPayInError(
                    "The previously processed deposit could not be found."
                ) from exc

            execution = SplitExecution.objects.filter(
                deposit=deposit,
            ).first()

            if execution is None:
                raise SandboxSalaryPayInError(
                    "The previous deposit has no split execution record."
                )

            result.update(
                {
                    "deposit_id": deposit.pk,
                    "execution_id": execution.pk,
                    "execution_status": execution.status,
                }
            )

        if not result.get("deposit_id"):
            raise SandboxSalaryPayInError(
                "The processed deposit reference was not returned."
            )

        return result