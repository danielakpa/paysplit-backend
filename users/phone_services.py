import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.utils import timezone

from .models import PhoneVerification


def generate_phone_otp(user, phone_number):
    # Generate a cryptographically secure six-digit OTP.
    otp = f"{secrets.randbelow(1000000):06d}"

    # Invalidate previous pending verification requests.
    PhoneVerification.objects.filter(
        user=user,
        verified_at__isnull=True,
    ).delete()

    verification = PhoneVerification.objects.create(
        user=user,
        phone_number=phone_number,
        otp_hash=make_password(otp),
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    # Development delivery only.
    # A real SMS provider must be integrated before production.
    if settings.DEBUG:
        print(f"PaySplit OTP for {phone_number}: {otp}")

    return verification