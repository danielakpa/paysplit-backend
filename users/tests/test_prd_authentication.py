from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail, signing
from django.test import override_settings
from django.urls import reverse

from rest_framework import status
from rest_framework.test import APITestCase

from users.utils import VERIFICATION_SALT


User = get_user_model()


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
)
class PRDAuthenticationTests(APITestCase):
    """
    PRD compliance tests for FR-01:
    Register an account and verify the user's email address.
    """

    def setUp(self):
        self.register_url = reverse("register")

        self.valid_registration_data = {
            "first_name": "Daniel",
            "last_name": "Akpa",
            "email": "daniel@example.com",
            "password": "PaySplit#Strong2026!",
            "password_confirm": "PaySplit#Strong2026!",
        }

    def create_user(self, email="existing@example.com"):
        return User.objects.create_user(
            email=email,
            password="PaySplit#Strong2026!",
            first_name="Existing",
            last_name="User",
        )

    # ---------------------------------------------------------
    # Registration
    # ---------------------------------------------------------

    def test_user_can_register_with_valid_details(self):
        response = self.client.post(
            self.register_url,
            self.valid_registration_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertTrue(
            User.objects.filter(
                email="daniel@example.com"
            ).exists()
        )

        user = User.objects.get(email="daniel@example.com")

        self.assertEqual(user.first_name, "Daniel")
        self.assertEqual(user.last_name, "Akpa")
        self.assertFalse(user.is_email_verified)
        self.assertTrue(user.check_password("PaySplit#Strong2026!"))

    def test_registration_normalizes_email_to_lowercase(self):
        data = self.valid_registration_data.copy()
        data["email"] = "  DANIEL@EXAMPLE.COM  "

        response = self.client.post(
            self.register_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertTrue(
            User.objects.filter(
                email="daniel@example.com"
            ).exists()
        )

    def test_registration_rejects_duplicate_email(self):
        self.create_user(email="daniel@example.com")

        response = self.client.post(
            self.register_url,
            self.valid_registration_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(User.objects.count(), 1)

    def test_registration_rejects_email_with_different_letter_case(self):
        self.create_user(email="daniel@example.com")

        data = self.valid_registration_data.copy()
        data["email"] = "DANIEL@EXAMPLE.COM"

        response = self.client.post(
            self.register_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(User.objects.count(), 1)

    def test_registration_rejects_mismatched_passwords(self):
        data = self.valid_registration_data.copy()
        data["password_confirm"] = "DifferentPassword#2026!"

        response = self.client.post(
            self.register_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(User.objects.count(), 0)

    def test_registration_rejects_missing_required_fields(self):
        required_fields = [
            "first_name",
            "last_name",
            "email",
            "password",
            "password_confirm",
        ]

        for field in required_fields:
            with self.subTest(field=field):
                data = self.valid_registration_data.copy()
                data.pop(field)

                response = self.client.post(
                    self.register_url,
                    data,
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

        self.assertEqual(User.objects.count(), 0)

    def test_registration_sends_verification_email(self):
        response = self.client.post(
            self.register_url,
            self.valid_registration_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertEqual(len(mail.outbox), 1)

        verification_email = mail.outbox[0]

        self.assertEqual(
            verification_email.to,
            ["daniel@example.com"],
        )

        self.assertIn(
            "Verify your PaySplit email",
            verification_email.subject,
        )

        self.assertIn(
            "expires after 24 hours",
            verification_email.body,
        )

    def test_registration_keeps_account_if_email_sending_fails(self):
        with patch(
            "users.views.send_verification_email",
            side_effect=Exception("Email service unavailable"),
        ):
            response = self.client.post(
                self.register_url,
                self.valid_registration_data,
                format="json",
            )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        self.assertTrue(
            User.objects.filter(
                email="daniel@example.com"
            ).exists()
        )

        self.assertIn(
            "could not be sent",
            response.data["message"],
        )

    # ---------------------------------------------------------
    # Email verification
    # ---------------------------------------------------------

    def test_user_can_verify_email_with_valid_token(self):
        user = self.create_user(email="daniel@example.com")

        token = signing.dumps(
            {"user_id": user.pk},
            salt=VERIFICATION_SALT,
        )

        response = self.client.get(
            reverse(
                "verify-email",
                kwargs={"token": token},
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        user.refresh_from_db()

        self.assertTrue(user.is_email_verified)

    def test_email_verification_rejects_invalid_token(self):
        response = self.client.get(
            reverse(
                "verify-email",
                kwargs={"token": "invalid-token"},
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_email_verification_rejects_expired_token(self):
        user = self.create_user(email="daniel@example.com")

        token = signing.dumps(
            {"user_id": user.pk},
            salt=VERIFICATION_SALT,
        )

        with patch(
            "users.views.signing.loads",
            side_effect=signing.SignatureExpired,
        ):
            response = self.client.get(
                reverse(
                    "verify-email",
                    kwargs={"token": token},
                )
            )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertIn(
            "expired",
            response.data["error"].lower(),
        )

        user.refresh_from_db()
        self.assertFalse(user.is_email_verified)

    def test_email_verification_rejects_token_with_wrong_signature(self):
        token = signing.dumps(
            {"user_id": 1},
            salt="incorrect-salt",
        )

        response = self.client.get(
            reverse(
                "verify-email",
                kwargs={"token": token},
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_email_verification_returns_not_found_for_unknown_user(self):
        token = signing.dumps(
            {"user_id": 999999},
            salt=VERIFICATION_SALT,
        )

        response = self.client.get(
            reverse(
                "verify-email",
                kwargs={"token": token},
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_already_verified_email_is_not_processed_again(self):
        user = self.create_user(email="daniel@example.com")
        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])

        token = signing.dumps(
            {"user_id": user.pk},
            salt=VERIFICATION_SALT,
        )

        response = self.client.get(
            reverse(
                "verify-email",
                kwargs={"token": token},
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertIn(
            "already verified",
            response.data["message"].lower(),
        )

        user.refresh_from_db()
        self.assertTrue(user.is_email_verified)