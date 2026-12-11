from django.contrib.auth.models import AbstractUser
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from phonenumber_field.modelfields import PhoneNumberField

from .managers import UserManager


class User(AbstractUser):
    username = None

    email = models.EmailField(
        unique=True,
        max_length=255,
    )

    phone_number = PhoneNumberField(
        unique=True,
        null=True,
        blank=True,
    )

    country = models.CharField(
        max_length=2,
        blank=True,
    )

    is_email_verified = models.BooleanField(default=False)
    is_phone_verified = models.BooleanField(default=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    def __str__(self):
        return self.email


class PhoneVerification(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="phone_verifications",
    )

    phone_number = PhoneNumberField()
    otp_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def is_expired(self):
        return timezone.now() >= self.expires_at

    def __str__(self):
        return f"Phone verification for user {self.user_id}"

class EmailVerification(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_verifications",
    )

    otp_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def is_expired(self):
        return timezone.now() >= self.expires_at

    def __str__(self):
        return f"Email verification for user {self.user_id}"
        

class KYCVerification(models.Model):

    class DocumentType(models.TextChoices):
        BVN = "BVN", "Bank Verification Number"
        NIN = "NIN", "National Identification Number"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="kyc",
    )

    document_type = models.CharField(
        max_length=10,
        choices=DocumentType.choices,
    )

    masked_document_number = models.CharField(
        max_length=30,
        blank=True,
    )

    provider = models.CharField(
        max_length=50,
        blank=True,
    )

    provider_reference = models.CharField(
        max_length=255,
        blank=True,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    rejection_reason = models.TextField(blank=True)

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_kyc_applications",
    )

    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.email} - {self.document_type} - {self.status}"


class SalaryPreference(models.Model):
    """
    Customer's expected monthly salary payday.

    This is informational only. It does not initiate deposits,
    transfers, or split executions.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="salary_preference",
    )

    expected_salary_day = models.PositiveSmallIntegerField(
        validators=[
            MinValueValidator(1),
            MaxValueValidator(31),
        ],
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    expected_salary_day__gte=1,
                    expected_salary_day__lte=31,
                ),
                name="salary_preference_day_between_1_and_31",
            ),
        ]

    def __str__(self):
        return (
            f"Expected payday: day {self.expected_salary_day} "
            f"for {self.user.email}"
        )

# ============================================================
# KYC NOTIFICATION SIGNAL
# ============================================================

from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender=KYCVerification)
def notify_kyc_decision(sender, instance, **kwargs):
    from finance.models import Notification
    from finance.services.notifications import create_notification

    if instance.status == KYCVerification.Status.APPROVED:
        event_type = Notification.EventType.KYC_APPROVED
        title = "Identity verification approved"
        message = (
            "Your identity verification has been approved. "
            "You can now use the verified features of PaySplit."
        )

    elif instance.status == KYCVerification.Status.REJECTED:
        event_type = Notification.EventType.KYC_REJECTED
        title = "Identity verification unsuccessful"
        reason = instance.rejection_reason or "Please contact support."
        message = (
            f"Your identity verification was not approved. Reason: {reason}"
        )

    else:
        return

    try:
        create_notification(
            user=instance.user,
            event_type=event_type,
            title=title,
            message=message,
            metadata={
                "kyc_verification_id": instance.pk,
                "status": instance.status,
            },
            dedupe_key=f"kyc:{instance.pk}:{instance.status}",
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "Could not create KYC notification."
        )
