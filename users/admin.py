from decimal import Decimal

from django.contrib import admin, messages
from django.db import transaction
from django.db.models import Sum
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html


from finance.models import (
    PaymentAttempt,
    SalaryAccount,
    SalaryDeposit,
    SplitAllocation,
    SplitExecution,
)

from .models import KYCVerification, PhoneVerification, User


class ReadOnlyModelAdmin(admin.ModelAdmin):
    """Allows authorized staff to inspect records without modifying them."""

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


@admin.register(User)
class UserAdmin(ReadOnlyModelAdmin):
    exclude = ("password",)

    change_list_template = "admin/users/user/change_list.html"

    list_display = (
        "id",
        "email",
        "phone_number",
        "country",
        "is_email_verified",
        "is_phone_verified",
        "kyc_status",
        "is_active",
        "is_staff",
        "date_joined",
        "financial_overview_link",
    )

    list_filter = (
        "country",
        "is_email_verified",
        "is_phone_verified",
        "is_active",
        "is_staff",
        "is_superuser",
    )

    search_fields = (
        "email",
        "phone_number",
        "first_name",
        "last_name",
    )

    list_select_related = ()
    ordering = ("-date_joined",)

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/financial-overview/",
                self.admin_site.admin_view(
                    self.financial_overview_view
                ),
                name="users_user_financial_overview",
            ),
        ]

        return custom_urls + super().get_urls()

    @admin.display(description="KYC status", ordering="kyc__status")
    def kyc_status(self, obj):
        try:
            return obj.kyc.get_status_display()
        except KYCVerification.DoesNotExist:
            return "Not submitted"

    @admin.display(description="Financial overview")
    def financial_overview_link(self, obj):
        url = reverse(
            "admin:users_user_financial_overview",
            args=[obj.pk],
        )

        return format_html(
            '<a class="button" href="{}">View details</a>',
            url,
        )

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied

        total_users = User.objects.count()

        approved_users = User.objects.filter(
            kyc__status=KYCVerification.Status.APPROVED
        ).count()

        not_approved_users = total_users - approved_users

        confirmed_salary_total = (
            SalaryDeposit.objects.filter(
                status=SalaryDeposit.Status.CONFIRMED,
                currency="NGN",
            ).aggregate(total=Sum("amount_minor"))["total"]
            or 0
        )

        dashboard_stats = {
            "total_users": total_users,
            "approved_users": approved_users,
            "not_approved_users": not_approved_users,
            "confirmed_salary_total": (
                Decimal(confirmed_salary_total) / Decimal("100")
            ),
        }

        extra_context = extra_context or {}
        extra_context["dashboard_stats"] = dashboard_stats

        return super().changelist_view(
            request,
            extra_context=extra_context,
        )

    def financial_overview_view(self, request, object_id):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied

        user = get_object_or_404(
            User.objects.all(),
            pk=object_id,
        )

        try:
            kyc = user.kyc
        except KYCVerification.DoesNotExist:
            kyc = None

        try:
            salary_account = user.salary_account
        except SalaryAccount.DoesNotExist:
            salary_account = None

        deposits = SalaryDeposit.objects.none()
        executions = SplitExecution.objects.none()
        allocations = SplitAllocation.objects.none()
        payment_attempts = PaymentAttempt.objects.none()

        if salary_account:
            deposits = (
                salary_account.deposits
                .select_related("ledger_transaction")
                .order_by("-created_at")
            )

            executions = (
                SplitExecution.objects.filter(
                    deposit__salary_account=salary_account
                )
                .select_related("deposit")
                .order_by("-created_at")
            )

            allocations = (
                SplitAllocation.objects.filter(
                    execution__deposit__salary_account=salary_account
                )
                .select_related(
                    "execution",
                    "execution__deposit",
                    "rule",
                    "rule__wallet",
                    "rule__beneficiary",
                    "ledger_transaction",
                )
                .order_by("-created_at")
            )

            payment_attempts = (
                PaymentAttempt.objects.filter(
                    allocation__execution__deposit__salary_account=salary_account
                )
                .select_related(
                    "allocation",
                    "allocation__execution",
                    "allocation__execution__deposit",
                )
                .order_by("-created_at")
            )

        confirmed_salary_total = (
            deposits.filter(
                status=SalaryDeposit.Status.CONFIRMED,
                currency="NGN",
            ).aggregate(total=Sum("amount_minor"))["total"]
            or 0
        )

        wallets = user.wallets.select_related(
            "ledger_account"
        ).order_by("created_at")

        beneficiaries = user.beneficiaries.order_by("created_at")

        split_rules = (
            user.split_rules.select_related(
                "wallet",
                "beneficiary",
            )
            .order_by("priority", "created_at")
        )

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": f"Financial overview: {user.email}",
            "original": user,
            "user_record": user,
            "kyc": kyc,
            "salary_account": salary_account,
            "deposits": deposits,
            "wallets": wallets,
            "beneficiaries": beneficiaries,
            "split_rules": split_rules,
            "executions": executions,
            "allocations": allocations,
            "payment_attempts": payment_attempts,
            "confirmed_salary_total": (
                Decimal(confirmed_salary_total) / Decimal("100")
            ),
            "user_changelist_url": reverse(
                "admin:users_user_changelist"
            ),
        }

        return render(
            request,
            "admin/users/user/financial_overview.html",
            context,
        )


@admin.register(KYCVerification)
class KYCVerificationAdmin(ReadOnlyModelAdmin):
    list_display = (
        "id",
        "user",
        "document_type",
        "masked_document_number",
        "provider",
        "status",
        "submitted_at",
        "reviewed_at",
        "reviewed_by",
        "review_link",
    )

    list_filter = (
        "document_type",
        "status",
        "provider",
    )

    search_fields = (
        "user__email",
        "masked_document_number",
        "provider_reference",
    )

    list_select_related = ("user", "reviewed_by")
    ordering = ("-submitted_at",)

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/review/",
                self.admin_site.admin_view(self.review_view),
                name="users_kycverification_review",
            ),
        ]

        return custom_urls + super().get_urls()

    @admin.display(description="Document number")
    def masked_document_number(self, obj):
        return obj.masked_document_number or "Not provided"

    @admin.display(description="Review")
    def review_link(self, obj):
        if obj.status != KYCVerification.Status.PENDING:
            return "Already reviewed"

        url = reverse(
            "admin:users_kycverification_review",
            args=[obj.pk],
        )

        return format_html(
            '<a class="button" href="{}">Review application</a>',
            url,
        )
    def review_view(self, request, object_id):
        if not request.user.has_perm("users.change_kycverification"):
            raise PermissionDenied

        if request.method == "POST":
            decision = request.POST.get("decision")
            rejection_reason = request.POST.get(
                "rejection_reason", ""
            ).strip()

            with transaction.atomic():
                verification = get_object_or_404(
                    KYCVerification.objects.select_for_update(),
                    pk=object_id,
                )

                if verification.status != KYCVerification.Status.PENDING:
                    messages.error(
                        request,
                        "This KYC application has already been reviewed.",
                    )
                    return redirect(
                        "admin:users_kycverification_changelist"
                    )

                if decision == "REJECT" and not rejection_reason:
                    messages.error(
                        request,
                        "A rejection reason is required.",
                    )
                    return redirect(request.path)

                if decision == "APPROVE":
                    verification.status = (
                        KYCVerification.Status.APPROVED
                    )
                    verification.rejection_reason = ""

                elif decision == "REJECT":
                    verification.status = (
                        KYCVerification.Status.REJECTED
                    )
                    verification.rejection_reason = rejection_reason

                else:
                    messages.error(
                        request,
                        "Invalid review decision.",
                    )
                    return redirect(request.path)

                verification.reviewed_by = request.user
                verification.reviewed_at = timezone.now()

                verification.save(
                    update_fields=[
                        "status",
                        "rejection_reason",
                        "reviewed_by",
                        "reviewed_at",
                        "updated_at",
                    ]
                )

            messages.success(
                request,
                f"KYC application successfully {verification.status.lower()}.",
            )

            return redirect(
                "admin:users_kycverification_changelist"
            )

        verification = get_object_or_404(
            KYCVerification,
            pk=object_id,
        )

        if verification.status != KYCVerification.Status.PENDING:
            messages.info(
                request,
                "This KYC application has already been reviewed.",
            )
            return redirect(
                "admin:users_kycverification_changelist"
            )

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Review KYC application",
            "verification": verification,
            "original": verification,
        }

        return render(
            request,
            "admin/users/kycverification/review.html",
            context,
        )

@admin.register(PhoneVerification)
class PhoneVerificationAdmin(ReadOnlyModelAdmin):
    exclude = ("otp_hash",)

    list_display = (
        "id",
        "user",
        "phone_number",
        "attempts",
        "expires_at",
        "verified_at",
        "created_at",
    )

    list_filter = (
        "verified_at",
        "created_at",
    )

    search_fields = (
        "user__email",
        "phone_number",
    )

    list_select_related = ("user",)
    ordering = ("-created_at",)