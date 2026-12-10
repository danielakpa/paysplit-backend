import json
import os
import urllib.request
import urllib.error
from email.utils import parseaddr

from django.conf import settings
from django.core import signing
from django.urls import reverse


VERIFICATION_SALT = "paysplit.email.verification"


def send_verification_email(user, request):
    api_key = os.getenv("BREVO_API_KEY")

    if not api_key:
        raise RuntimeError("BREVO_API_KEY is not configured.")

    token = signing.dumps(
        {"user_id": user.pk},
        salt=VERIFICATION_SALT,
    )

    verification_path = reverse(
        "verify-email",
        kwargs={"token": token},
    )

    verification_url = request.build_absolute_uri(
        verification_path
    )

    sender_name, sender_email = parseaddr(
        settings.DEFAULT_FROM_EMAIL
    )

    if not sender_email:
        raise RuntimeError("PaySplit sender email is not configured.")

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
        "subject": "Verify your PaySplit email",
        "textContent": (
            f"Hello {user.first_name},\n\n"
            "Please verify your email address using this link:\n"
            f"{verification_url}\n\n"
            "This link expires after 24 hours."
        ),
    }

    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=data,
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "PaySplit/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode(
            "utf-8",
            errors="replace",
        )
        raise RuntimeError(
            f"Brevo email error ({exc.code}): {error_body}"
        ) from exc

    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Brevo connection error: {exc.reason}"
        ) from exc