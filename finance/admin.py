from decimal import Decimal
import uuid

from django import forms
from django.contrib import admin, messages
from django.core import signing
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from .models import (
    Beneficiary,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentAttempt,
    PaymentWebhookEvent,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
    SplitRule,
    Wallet,
)
from .services.sandbox_salary_payin import (
    SandboxSalaryPayInError,
    SandboxSalaryPayInService,
)


class ReadOnlyModelAdmin(admin.ModelAdmin):
    """
    Allows authorized staff to inspect financial records
    without adding, editing, or deleting them.
    """

    def get_readonly_fields(self, request, obj=None):
        excluded = set(self.get_exclude(request, obj) or ())
        return tuple(
            field.name
            for field in self.model._meta.concrete_fields
            if field.name not in excluded
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class SandboxPayInForm(forms.Form):
    amount = forms.DecimalField(
        label="Salary amount (NGN)",
        min_value=Decimal("0.01"),
        max_digits=14,
        decimal_places=2,
        help_text="Enter the amount in naira. For example: 150000.00",
        widget=forms.NumberInput(
            attrs={
                "step": "0.01",
                "min": "0.01",
                "placeholder": "150000.00",
            }
        ),
    )


@admin.register(SalaryAccount)
class SalaryAccountAdmin(ReadOnlyModelAdmin):

    exclude = ("account_number",)

    list_display = (
        "id",
        "user",
        "provider",
        "masked_account_number",
        "bank_name",
        "currency",
        "status",
        "sandbox_payin_link",
        "created_at",
    )
    list_filter = ("status", "provider", "currency")

    # Do not allow searching by the full account number.
    search_fields = (
        "user__email",
        "provider",
        "provider_account_id",
    )

    list_select_related = ("user", "ledger_account")
    ordering = ("-created_at",)

    PAYIN_TOKEN_SALT = "finance.admin.sandbox_salary_payin"
    PAYIN_TOKEN_MAX_AGE = 600

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        return tuple(dict.fromkeys((*fields, "masked_account_number")))

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/sandbox-pay-in/",
                self.admin_site.admin_view(self.sandbox_payin_view),
                name="finance_salaryaccount_sandbox_payin",
            ),
        ]
        return custom_urls + super().get_urls()

    @admin.display(description="Sandbox pay-in")
    def sandbox_payin_link(self, obj):
        if obj.provider != "SANDBOX":
            return "Not available"

        url = reverse(
            "admin:finance_salaryaccount_sandbox_payin",
            args=[obj.pk],
        )
        return format_html(
            '<a class="button" href="{}">Sandbox pay-in</a>',
            url,
        )

    def _payin_context(self, request, salary_account, **extra):
        return {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Admin sandbox salary pay-in",
            "original": salary_account,
            "salary_account": salary_account,
            "form": SandboxPayInForm(),
            **extra,
        }

    def sandbox_payin_view(self, request, object_id):
        if not request.user.has_perm("finance.add_salarydeposit"):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied

        salary_account = get_object_or_404(
            SalaryAccount.objects.select_related("user", "ledger_account"),
            pk=object_id,
        )

        if (
            salary_account.provider != "SANDBOX"
            or salary_account.user.country != "NG"
            or salary_account.currency != "NGN"
        ):
            messages.error(
                request,
                "Sandbox pay-in is only available for Nigerian NGN sandbox accounts.",
            )
            return redirect("admin:finance_salaryaccount_changelist")

        if request.method == "GET":
            return render(
                request,
                "admin/finance/salaryaccount/sandbox_payin.html",
                self._payin_context(request, salary_account),
            )

        action = request.POST.get("action")

        if action == "preview":
            form = SandboxPayInForm(request.POST)

            if not form.is_valid():
                return render(
                    request,
                    "admin/finance/salaryaccount/sandbox_payin.html",
                    self._payin_context(
                        request,
                        salary_account,
                        form=form,
                    ),
                )

            amount_minor = int(form.cleaned_data["amount"] * 100)

            confirmation_token = signing.dumps(
                {
                    "salary_account_id": salary_account.pk,
                    "amount_minor": amount_minor,
                    "request_id": uuid.uuid4().hex,
                    "admin_user_id": request.user.pk,
                },
                salt=self.PAYIN_TOKEN_SALT,
            )

            return render(
                request,
                "admin/finance/salaryaccount/sandbox_payin.html",
                self._payin_context(
                    request,
                    salary_account,
                    confirming=True,
                    amount_minor=amount_minor,
                    amount_display=f"{Decimal(amount_minor) / 100:,.2f}",
                    confirmation_token=confirmation_token,
                ),
            )

        if action == "confirm":
            confirmation_token = request.POST.get(
                "confirmation_token",
                "",
            )

            try:
                token_data = signing.loads(
                    confirmation_token,
                    salt=self.PAYIN_TOKEN_SALT,
                    max_age=self.PAYIN_TOKEN_MAX_AGE,
                )
            except signing.BadSignature:
                messages.error(
                    request,
                    "The confirmation has expired or is invalid. Start again.",
                )
                return redirect(
                    "admin:finance_salaryaccount_sandbox_payin",
                    object_id=salary_account.pk,
                )

            if (
                token_data.get("salary_account_id") != salary_account.pk
                or token_data.get("admin_user_id") != request.user.pk
            ):
                messages.error(
                    request,
                    "The confirmation does not match this account or administrator.",
                )
                return redirect(
                    "admin:finance_salaryaccount_sandbox_payin",
                    object_id=salary_account.pk,
                )

            amount_minor = token_data.get("amount_minor")
            request_id = token_data.get("request_id")

            try:
                result = SandboxSalaryPayInService.initiate(
                    salary_account_id=salary_account.pk,
                    amount_minor=amount_minor,
                    initiated_by=request.user,
                    request_id=request_id,
                )
            except SandboxSalaryPayInError as exc:
                messages.error(request, str(exc))
                return redirect(
                    "admin:finance_salaryaccount_sandbox_payin",
                    object_id=salary_account.pk,
                )

            deposit = SalaryDeposit.objects.get(
                pk=result["deposit_id"]
            )

            self.log_change(
                request,
                salary_account,
                (
                    "Initiated sandbox salary pay-in. "
                    f"Deposit ID: {deposit.pk}; "
                    f"Amount: {deposit.amount_minor} minor units; "
                    f"Duplicate: {result['duplicate']}."
                ),
            )

            return render(
                request,
                "admin/finance/salaryaccount/sandbox_payin.html",
                self._payin_context(
                    request,
                    salary_account,
                    completed=True,
                    deposit=deposit,
                    result=result,
                    amount_display=(
                        f"{Decimal(deposit.amount_minor) / 100:,.2f}"
                    ),
                ),
            )

        messages.error(request, "Invalid pay-in action.")
        return redirect(
            "admin:finance_salaryaccount_sandbox_payin",
            object_id=salary_account.pk,
        )

    @admin.display(description="Account number")
    def masked_account_number(self, obj):
        if not obj.account_number:
            return "Not provided"

        return f"••••{obj.account_number[-4:]}"

@admin.register(SalaryDeposit)
class SalaryDepositAdmin(ReadOnlyModelAdmin):

    list_display = (
        "id",
        "salary_account",
        "provider",
        "provider_reference",
        "amount_minor",
        "currency",
        "status",
        "received_at",
        "confirmed_at",
    )

    list_filter = (
        "status",
        "provider",
        "currency",
    )

    # Never expose or search by the full salary account number.
    search_fields = (
        "provider_reference",
        "salary_account__user__email",
    )

    list_select_related = (
        "salary_account",
        "salary_account__user",
    )

    ordering = ("-created_at",)

@admin.register(Wallet)
class WalletAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "name", "user", "currency", "status", "created_at",
    )
    list_filter = ("status", "currency")
    search_fields = ("name", "user__email", "description")
    list_select_related = ("user", "ledger_account")
    ordering = ("-created_at",)


@admin.register(Beneficiary)
class BeneficiaryAdmin(ReadOnlyModelAdmin):
    exclude = ("account_number",)

    list_display = (
        "id", "name", "user", "bank_name",
        "masked_account_number", "currency", "status", "created_at",
    )
    list_filter = ("status", "currency", "bank_name")
    search_fields = ("name", "user__email", "bank_name", "bank_code")
    list_select_related = ("user",)
    ordering = ("-created_at",)

    @admin.display(description="Account number")
    def masked_account_number(self, obj):
        if not obj.account_number:
            return "Not provided"
        return f"••••{obj.account_number[-4:]}"


@admin.register(SplitRule)
class SplitRuleAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "user", "method", "amount_minor",
        "percentage", "priority", "is_active", "created_at",
    )
    list_filter = ("method", "is_active", "priority")
    search_fields = ("user__email",)
    list_select_related = ("user", "wallet", "beneficiary")
    ordering = ("priority", "created_at")

@admin.register(LedgerAccount)
class LedgerAccountAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "name", "account_type", "user", "currency",
        "normal_balance", "is_system", "created_at",
    )
    list_filter = (
        "account_type", "currency", "normal_balance", "is_system",
    )
    search_fields = ("name", "user__email")
    list_select_related = ("user",)
    ordering = ("-created_at",)


@admin.register(LedgerTransaction)
class LedgerTransactionAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "reference", "transaction_type", "status", "created_at",
    )
    list_filter = ("transaction_type", "status")
    search_fields = ("reference", "idempotency_key", "description")
    ordering = ("-created_at",)


@admin.register(LedgerEntry)
class LedgerEntryAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "transaction", "account", "direction",
        "amount_minor", "created_at",
    )
    list_filter = ("direction",)
    search_fields = ("transaction__reference", "account__name")
    list_select_related = ("transaction", "account")
    ordering = ("-created_at",)


@admin.register(SplitExecution)
class SplitExecutionAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "deposit", "status", "total_salary_minor",
        "total_allocated_minor", "started_at", "completed_at",
    )
    list_filter = ("status",)
    search_fields = (
        "deposit__provider_reference",
        "deposit__salary_account__user__email",
    )
    list_select_related = ("deposit", "deposit__salary_account")
    ordering = ("-created_at",)


@admin.register(SplitAllocation)
class SplitAllocationAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id", "execution", "rule", "amount_minor",
        "status", "failure_reason", "created_at",
    )
    list_filter = ("status",)
    search_fields = (
        "execution__deposit__provider_reference",
        "rule__user__email",
    )
    list_select_related = ("execution", "rule")
    ordering = ("-created_at",)


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(ReadOnlyModelAdmin):
    exclude = ("provider_response",)

    list_display = (
        "id",
        "reference",
        "provider",
        "customer_email",
        "salary_deposit_reference",
        "attempt_number",
        "amount_minor",
        "currency",
        "status",
        "failure_reason",
        "initiated_at",
        "completed_at",
    )

    list_filter = (
        "provider",
        "status",
        "currency",
        "initiated_at",
        "completed_at",
    )

    search_fields = (
        "reference",
        "provider_reference",
        "idempotency_key",
        "allocation__execution__deposit__provider_reference",
        "allocation__execution__deposit__salary_account__user__email",
    )

    list_select_related = (
        "allocation",
        "allocation__execution",
        "allocation__execution__deposit",
        "allocation__execution__deposit__salary_account",
        "allocation__execution__deposit__salary_account__user",
    )

    ordering = ("-created_at",)

    @admin.display(description="Customer")
    def customer_email(self, obj):
        return (
            obj.allocation.execution.deposit.salary_account.user.email
        )

    @admin.display(description="Salary deposit reference")
    def salary_deposit_reference(self, obj):
        return obj.allocation.execution.deposit.provider_reference



@admin.register(PaymentWebhookEvent)
class PaymentWebhookEventAdmin(ReadOnlyModelAdmin):
    exclude = ("payload",)

    list_display = (
        "id",
        "provider",
        "event_id",
        "event_type",
        "signature_verified",
        "status",
        "processing_error",
        "received_at",
        "processed_at",
    )

    list_filter = (
        "provider",
        "status",
        "signature_verified",
        "event_type",
        "received_at",
    )

    search_fields = (
        "provider",
        "event_id",
        "event_type",
        "processing_error",
    )

    ordering = ("-received_at",)
