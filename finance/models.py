from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ImmutableLedgerQuerySet(models.QuerySet):
    """
    Prevent ordinary bulk updates and deletions of ledger records.

    New ledger entries can still be created through bulk_create().
    """

    def update(self, **kwargs):
        raise ValidationError(
            "Ledger records cannot be modified through bulk updates."
        )

    def delete(self):
        raise ValidationError(
            "Ledger records cannot be deleted."
        )

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError(
            "Ledger records cannot be modified through bulk updates."
        )


class ImmutableLedgerManager(
    models.Manager.from_queryset(ImmutableLedgerQuerySet)
):
    pass

# ============================================================
# COMMON FINANCIAL SETTINGS
# ============================================================

class Currency(models.TextChoices):
    NGN = "NGN", "Nigerian Naira"



# ============================================================
# SALARY COLLECTION ACCOUNT
# ============================================================

class SalaryAccount(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        CLOSED = "CLOSED", "Closed"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="salary_account",
    )

    provider = models.CharField(max_length=50)

    provider_account_id = models.CharField(
        max_length=150,
        unique=True,
        null=True,
        blank=True,
    )

    account_number = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
    )

    account_name = models.CharField(max_length=150, blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_code = models.CharField(max_length=20, blank=True)

    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.NGN,
    )

    ledger_account = models.OneToOneField(
        "LedgerAccount",
        on_delete=models.PROTECT,
        related_name="salary_account",
        null=True,
        blank=True,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Salary account - {self.user.email}"

# ============================================================
# WALLETS
# ============================================================

class Wallet(models.Model):

    class Category(models.TextChoices):
        SAVINGS = "SAVINGS", "Savings"
        EMERGENCY = "EMERGENCY", "Emergency"
        RENT = "RENT", "Rent"
        BILLS = "BILLS", "Bills"
        EDUCATION = "EDUCATION", "Education"
        TRAVEL = "TRAVEL", "Travel"
        INVESTMENT = "INVESTMENT", "Investment"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        FROZEN = "FROZEN", "Frozen"
        CLOSED = "CLOSED", "Closed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="wallets",
    )

    name = models.CharField(max_length=100)

    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.OTHER,
    )

    target_amount_minor = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    description = models.CharField(max_length=255, blank=True)

    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.NGN,
    )

    ledger_account = models.OneToOneField(
        "LedgerAccount",
        on_delete=models.PROTECT,
        related_name="wallet",
        null=True,
        blank=True,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name"],
                name="unique_wallet_name_per_user",
            ),
            models.CheckConstraint(
                condition=Q(target_amount_minor__isnull=True) | Q(target_amount_minor__gt=0),
                name="wallet_target_amount_positive",
            ),
        ]

    def __str__(self):
        return f"{self.name} - {self.user.email}"


# ============================================================
# EXTERNAL BENEFICIARIES
# ============================================================

class Beneficiary(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending verification"
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"
        DISABLED = "DISABLED", "Disabled"

    paystack_recipient_code = models.CharField(
        max_length=150,
        blank=True,
        default="",
    )
    
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="beneficiaries",
    )

    name = models.CharField(max_length=150)

    # Customer-defined purpose/category for this beneficiary.
    category = models.CharField(max_length=50, default="OTHER")

    # Optional transfer narration sent with supported bank transfers.
    narration = models.CharField(max_length=255, blank=True)

    bank_name = models.CharField(max_length=100)

    bank_code = models.CharField(max_length=20)

    account_number = models.CharField(max_length=30)

    account_name = models.CharField(max_length=150, blank=True)

    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.NGN,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    provider_reference = models.CharField(
        max_length=150,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} - {self.bank_name}"


# ============================================================
# SALARY SPLIT RULES
# ============================================================

class SplitRule(models.Model):

    class Method(models.TextChoices):
        FIXED = "FIXED", "Fixed amount"
        PERCENTAGE = "PERCENTAGE", "Percentage"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="split_rules",
    )

    wallet = models.ForeignKey(
        Wallet,
        on_delete=models.PROTECT,
        related_name="split_rules",
        null=True,
        blank=True,
    )

    beneficiary = models.ForeignKey(
        Beneficiary,
        on_delete=models.PROTECT,
        related_name="split_rules",
        null=True,
        blank=True,
    )

    method = models.CharField(
        max_length=15,
        choices=Method.choices,
    )

    # Fixed amount in kobo.
    amount_minor = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    # Percentage of the original confirmed salary.
    percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )

    priority = models.PositiveSmallIntegerField()

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["priority", "created_at"]

        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(wallet__isnull=False, beneficiary__isnull=True)
                    | Q(wallet__isnull=True, beneficiary__isnull=False)
                ),
                name="split_rule_exactly_one_destination",
            ),

            models.CheckConstraint(
                condition=(
                    Q(
                        method="FIXED",
                        amount_minor__gt=0,
                        percentage__isnull=True,
                    )
                    | Q(
                        method="PERCENTAGE",
                        percentage__gt=0,
                        percentage__lte=100,
                        amount_minor__isnull=True,
                    )
                ),
                name="split_rule_valid_method_amount",
            ),

            models.CheckConstraint(
                condition=Q(priority__gte=1, priority__lte=10),
                name="split_rule_priority_between_1_and_10",
            ),

            models.UniqueConstraint(
                fields=["wallet"],
                condition=Q(wallet__isnull=False),
                name="one_split_rule_per_wallet",
            ),

            models.UniqueConstraint(
                fields=["beneficiary"],
                condition=Q(beneficiary__isnull=False),
                name="one_split_rule_per_beneficiary",
            ),
        ]

    def clean(self):
        if self.wallet and self.wallet.user_id != self.user_id:
            raise ValidationError(
                "The selected wallet does not belong to this user."
            )

        if self.beneficiary and self.beneficiary.user_id != self.user_id:
            raise ValidationError(
                "The selected beneficiary does not belong to this user."
            )

    def __str__(self):
        return f"Split rule {self.pk} - Priority {self.priority}"


# ============================================================
# SALARY DEPOSITS
# ============================================================
class SalaryDeposit(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        FAILED = "FAILED", "Failed"

    salary_account = models.ForeignKey(
        SalaryAccount,
        on_delete=models.PROTECT,
        related_name="deposits",
    )

    provider = models.CharField(max_length=50)

    provider_reference = models.CharField(max_length=150)

    amount_minor = models.PositiveBigIntegerField()

    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.NGN,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    # The ledger transaction that records this salary deposit.
    # Null until the confirmed deposit is posted to the ledger.
    ledger_transaction = models.OneToOneField(
        "LedgerTransaction",
        on_delete=models.PROTECT,
        related_name="salary_deposit",
        null=True,
        blank=True,
    )

    received_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "provider_reference"],
                name="unique_salary_provider_reference",
            ),
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0),
                name="salary_deposit_amount_positive",
            ),
        ]

    def __str__(self):
        return f"Salary deposit {self.provider_reference}"

# ============================================================
# LEDGER ACCOUNTS
# ============================================================

class LedgerAccount(models.Model):

    class AccountType(models.TextChoices):
        SALARY_COLLECTION = "SALARY_COLLECTION", "Salary collection"
        WALLET = "WALLET", "Wallet"
        EXTERNAL_CLEARING = "EXTERNAL_CLEARING", "External clearing"
        BENEFICIARY_PAYABLE = "BENEFICIARY_PAYABLE", "Beneficiary payable"
        PLATFORM_CLEARING = "PLATFORM_CLEARING", "Platform clearing"
        FEE_REVENUE = "FEE_REVENUE", "Fee revenue"

    class NormalBalance(models.TextChoices):
        DEBIT = "DEBIT", "Debit"
        CREDIT = "CREDIT", "Credit"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ledger_accounts",
        null=True,
        blank=True,
    )

    name = models.CharField(max_length=150)

    account_type = models.CharField(
        max_length=30,
        choices=AccountType.choices,
    )

    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.NGN,
    )

    normal_balance = models.CharField(
        max_length=6,
        choices=NormalBalance.choices,
        default=NormalBalance.CREDIT,
    )

    is_system = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account_type", "currency"],
                condition=Q(is_system=True),
                name="unique_system_ledger_account_per_currency",
            ),
        ]

    def clean(self):
        if self.is_system and self.user_id is not None:
            raise ValidationError(
                "System ledger accounts cannot belong to a user."
            )

        if not self.is_system and self.user_id is None:
            raise ValidationError(
                "Customer ledger accounts must belong to a user."
            )

    def __str__(self):
        return f"{self.name} ({self.account_type})"

# ============================================================
# LEDGER TRANSACTIONS
# ============================================================

class LedgerTransaction(models.Model):

    class TransactionType(models.TextChoices):
        SALARY_DEPOSIT = "SALARY_DEPOSIT", "Salary deposit"
        WALLET_ALLOCATION = "WALLET_ALLOCATION", "Wallet allocation"
        BENEFICIARY_TRANSFER = "BENEFICIARY_TRANSFER", "Beneficiary transfer"
        WALLET_TO_SALARY = "WALLET_TO_SALARY", "Wallet to salary"
        FEE = "FEE", "Transaction fee"
        REFUND = "REFUND", "Refund"
        REVERSAL = "REVERSAL", "Reversal"

    class Status(models.TextChoices):
        POSTED = "POSTED", "Posted"
        REVERSED = "REVERSED", "Reversed"

    reference = models.CharField(
        max_length=150,
        unique=True,
    )

    idempotency_key = models.CharField(
        max_length=150,
        unique=True,
    )

    transaction_type = models.CharField(
        max_length=30,
        choices=TransactionType.choices,
    )

    description = models.CharField(max_length=255, blank=True)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.POSTED,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableLedgerManager()

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError(
                "Posted ledger transactions cannot be modified directly."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Ledger transactions cannot be deleted."
        )

    def __str__(self):
        return f"{self.reference} - {self.transaction_type}"

# ============================================================
# DOUBLE-ENTRY LEDGER ENTRIES
# ============================================================

class LedgerEntry(models.Model):

    class Direction(models.TextChoices):
        DEBIT = "DEBIT", "Debit"
        CREDIT = "CREDIT", "Credit"

    transaction = models.ForeignKey(
        LedgerTransaction,
        on_delete=models.PROTECT,
        related_name="entries",
    )

    account = models.ForeignKey(
        LedgerAccount,
        on_delete=models.PROTECT,
        related_name="entries",
    )

    direction = models.CharField(
        max_length=6,
        choices=Direction.choices,
    )

    amount_minor = models.PositiveBigIntegerField()

    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableLedgerManager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_minor__gt=0),
                name="ledger_entry_amount_positive",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError(
                "Ledger entries are immutable and cannot be updated."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Ledger entries cannot be deleted."
        )

    def __str__(self):
        return (
            f"{self.direction} {self.amount_minor} "
            f"for {self.transaction.reference}"
        )

# ============================================================
# SPLIT EXECUTIONS
# ============================================================

class SplitExecution(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESSFUL = "SUCCESSFUL", "Successful"
        PARTIALLY_COMPLETED = (
            "PARTIALLY_COMPLETED",
            "Partially completed",
        )
        FAILED = "FAILED", "Failed"

    deposit = models.OneToOneField(
        SalaryDeposit,
        on_delete=models.PROTECT,
        related_name="split_execution",
    )

    status = models.CharField(
        max_length=25,
        choices=Status.choices,
        default=Status.PENDING,
    )

    total_salary_minor = models.PositiveBigIntegerField()

    total_allocated_minor = models.PositiveBigIntegerField(default=0)

    started_at = models.DateTimeField(default=timezone.now)

    completed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Split execution for deposit {self.deposit_id}"


# ============================================================
# INDIVIDUAL SPLIT ALLOCATIONS
# ============================================================
class SplitAllocation(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESSFUL = "SUCCESSFUL", "Successful"
        SKIPPED = "SKIPPED", "Skipped"
        FAILED = "FAILED", "Failed"

    execution = models.ForeignKey(
        SplitExecution,
        on_delete=models.PROTECT,
        related_name="allocations",
    )

    rule = models.ForeignKey(
        SplitRule,
        on_delete=models.PROTECT,
        related_name="allocations",
    )

    amount_minor = models.PositiveBigIntegerField()

    # Amount requested by the rule and funds available when it was evaluated.
    # These preserve the reason a rule was skipped for historical review.
    requested_amount_minor = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    available_amount_minor = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    failure_reason = models.CharField(max_length=255, blank=True)

    # The ledger transaction that records this allocation.
    # Null until the allocation has been financially processed.
    ledger_transaction = models.OneToOneField(
        "LedgerTransaction",
        on_delete=models.PROTECT,
        related_name="split_allocation",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["execution", "rule"],
                name="one_allocation_per_rule_per_execution",
            ),
            models.CheckConstraint(
                condition=(
                    Q(amount_minor__gt=0)
                    | Q(amount_minor=0, status="SKIPPED")
                ),
                name="split_allocation_valid_amount",
            ),
        ]

    def __str__(self):
        return f"Allocation {self.pk} - {self.status}"


# ============================================================
# PAYMENT ATTEMPTS
# ============================================================

class PaymentAttempt(models.Model):

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESSFUL = "SUCCESSFUL", "Successful"
        FAILED = "FAILED", "Failed"
        UNKNOWN = "UNKNOWN", "Unknown"

    allocation = models.ForeignKey(
        SplitAllocation,
        on_delete=models.PROTECT,
        related_name="payment_attempts",
    )

    provider = models.CharField(max_length=50)

    reference = models.CharField(
        max_length=150,
        unique=True,
    )

    provider_reference = models.CharField(
        max_length=150,
        null=True,
        blank=True,
    )

    idempotency_key = models.CharField(
        max_length=150,
        unique=True,
    )

    attempt_number = models.PositiveSmallIntegerField(default=1)

    amount_minor = models.PositiveBigIntegerField()

    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.NGN,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    provider_response = models.JSONField(
        default=dict,
        blank=True,
    )

    failure_reason = models.CharField(
        max_length=255,
        blank=True,
    )

    initiated_at = models.DateTimeField(
        default=timezone.now,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["allocation", "attempt_number"],
                name="unique_payment_attempt_number",
            ),

            models.UniqueConstraint(
                fields=["provider", "provider_reference"],
                condition=Q(provider_reference__isnull=False),
                name="unique_provider_payment_reference",
            ),

            models.CheckConstraint(
                condition=Q(amount_minor__gt=0),
                name="payment_attempt_amount_positive",
            ),

            models.CheckConstraint(
                condition=Q(attempt_number__gte=1),
                name="payment_attempt_number_positive",
            ),
        ]

    def __str__(self):
        return (
            f"Payment attempt {self.reference} "
            f"- {self.status}"
        )


# ============================================================
# PAYMENT WEBHOOK EVENTS
# ============================================================

class PaymentWebhookEvent(models.Model):

    class Status(models.TextChoices):
        RECEIVED = "RECEIVED", "Received"
        PROCESSING = "PROCESSING", "Processing"
        PROCESSED = "PROCESSED", "Processed"
        FAILED = "FAILED", "Failed"

    provider = models.CharField(max_length=50)

    event_id = models.CharField(max_length=150)

    event_type = models.CharField(max_length=100)

    payload = models.JSONField(default=dict)

    signature_verified = models.BooleanField(default=False)

    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.RECEIVED,
    )

    processing_error = models.CharField(
        max_length=255,
        blank=True,
    )

    received_at = models.DateTimeField(auto_now_add=True)

    processed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-received_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["provider", "event_id"],
                name="unique_payment_webhook_event",
            ),
        ]

    def __str__(self):
        return (
            f"{self.provider} - {self.event_id} "
            f"- {self.status}"
        )

# ============================================================
# USER NOTIFICATIONS
# ============================================================

class Notification(models.Model):

    class EventType(models.TextChoices):
        SPLIT_COMPLETED = "SPLIT_COMPLETED", "Split completed"
        TRANSFER_FAILED = "TRANSFER_FAILED", "Transfer failed"
        KYC_APPROVED = "KYC_APPROVED", "KYC approved"
        KYC_REJECTED = "KYC_REJECTED", "KYC rejected"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )

    event_type = models.CharField(
        max_length=30,
        choices=EventType.choices,
    )

    title = models.CharField(max_length=150)
    message = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)

    dedupe_key = models.CharField(
        max_length=160,
        blank=True,
        default="",
    )

    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "is_read", "-created_at"],
                name="notif_user_read_created_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "dedupe_key"],
                condition=~Q(dedupe_key=""),
                name="uniq_notif_user_dedupe",
            ),
        ]

    def __str__(self):
        return f"{self.user_id}: {self.title}"


# ============================================================
# FINANCIAL NOTIFICATION SIGNALS
# ============================================================

from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender=SplitExecution)
def notify_split_completion(sender, instance, **kwargs):
    if instance.status != SplitExecution.Status.SUCCESSFUL:
        return

    try:
        user = instance.deposit.salary_account.user

        from finance.services.notifications import create_notification

        create_notification(
            user=user,
            event_type=Notification.EventType.SPLIT_COMPLETED,
            title="Salary split completed",
            message=(
                "Your salary split has been completed successfully. "
                "Your allocations have been processed."
            ),
            metadata={"execution_id": instance.pk},
            dedupe_key=f"split-completed:{instance.pk}",
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "Could not create salary split notification."
        )


@receiver(post_save, sender=PaymentAttempt)
def notify_failed_beneficiary_transfer(sender, instance, **kwargs):
    if instance.status != PaymentAttempt.Status.FAILED:
        return

    try:
        allocation = instance.allocation
        user = allocation.execution.deposit.salary_account.user

        beneficiary = (
            allocation.rule.beneficiary
            if allocation.rule_id
            else None
        )

        beneficiary_name = (
            beneficiary.name
            if beneficiary
            else "your beneficiary"
        )

        from finance.services.notifications import create_notification

        create_notification(
            user=user,
            event_type=Notification.EventType.TRANSFER_FAILED,
            title="Beneficiary transfer failed",
            message=(
                f"Your transfer to {beneficiary_name} could not "
                "be completed. Please review the transaction."
            ),
            metadata={
                "payment_attempt_id": instance.pk,
                "beneficiary_id": (
                    beneficiary.pk if beneficiary else None
                ),
                "reference": instance.reference,
            },
            dedupe_key=f"transfer-failed:{instance.pk}",
        )

    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "Could not create beneficiary transfer notification."
        )