import json
import os
import secrets
import urllib.request
import urllib.error

from datetime import timedelta
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.utils import timezone

from .models import EmailVerification


def generate_email_otp(user):
    otp = f"{secrets.randbelow(1000000):06d}"

    # Invalidate previous pending OTPs.
    EmailVerification.objects.filter(
        user=user,
        verified_at__isnull=True,
    ).delete()

    verification = EmailVerification.objects.create(
        user=user,
        otp_hash=make_password(otp),
        expires_at=timezone.now() + timedelta(minutes=10),
    )

    api_key = os.getenv("BREVO_API_KEY")

    if not api_key:
        verification.delete()
        raise RuntimeError("BREVO_API_KEY is not configured.")

    sender_name = "PaySplit"
    sender_email = settings.DEFAULT_FROM_EMAIL

    from email.utils import parseaddr

    sender_name, sender_email = parseaddr(sender_email)

    payload = {
        "sender": {
            "name": sender_name or "PaySplit",
            "email": sender_email,
        },
        "to": [
            {
                "email": user.email,
                "name": user.first_name or user.email,
            }
        ],
        "subject": "Your PaySplit verification code",
        "textContent": (
            f"Hello {user.first_name or 'there'},\n\n"
            f"Your PaySplit verification code is: {otp}\n\n"
            "This code expires in 10 minutes.\n"
            "If you did not request this code, ignore this email."
        ),
    }

    request = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return verification

    except urllib.error.HTTPError as exc:
        verification.delete()
        error = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Brevo email error ({exc.code}): {error}"
        ) from exc

    except urllib.error.URLError as exc:
        verification.delete()
        raise RuntimeError(
            f"Brevo connection error: {exc.reason}"
        ) from exc