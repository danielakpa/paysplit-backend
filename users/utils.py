from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.urls import reverse


VERIFICATION_SALT = "paysplit.email.verification"


def send_verification_email(user, request):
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

    send_mail(
        subject="Verify your PaySplit email",
        message=(
            f"Hello {user.first_name},\n\n"
            "Please verify your email address using this link:\n"
            f"{verification_url}\n\n"
            "This link expires after 24 hours."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )