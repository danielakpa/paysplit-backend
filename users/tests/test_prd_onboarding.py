from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.utils import timezone

from rest_framework import status
from rest_framework.test import APITestCase

from users.models import PhoneVerification, KYCVerification
from users.kyc_providers import KYCProviderError


User = get_user_model()


class PRDPhoneOnboardingTests(APITestCase):
    """
    PRD onboarding tests covering phone verification.

    Covers:
    - Authenticated OTP requests.
    - Phone number validation.
    - OTP expiry.
    - OTP attempt limits.
    - Successful phone verification.
    - Duplicate phone protection.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="customer@example.com",
            password="StrongPassword#2026!",
            first_name="Daniel",
            last_name="Akpa",
        )

        self.request_url = "/api/auth/phone/request-otp/"
        self.verify_url = "/api/auth/phone/verify-otp/"

        self.phone_number = "+2348012345678"
        self.otp = "123456"

        self.client.force_authenticate(user=self.user)

    def generate_test_otp(self, user, phone_number=None):
        phone_number = phone_number or self.phone_number

        # Invalidate any previous pending OTP for this user.
        PhoneVerification.objects.filter(
            user=user,
            verified_at__isnull=True,
        ).delete()

        # Create a new OTP verification record.
        verification = PhoneVerification.objects.create(
            user=user,
            phone_number=phone_number,
            otp_hash=make_password(self.otp),
            expires_at=timezone.now() + timedelta(minutes=5),
        )

        return verification

    def request_test_otp(self):
        with patch(
            "users.phone_views.generate_phone_otp",
            side_effect=self.generate_test_otp,
        ):
            return self.client.post(
                self.request_url,
                {"phone_number": self.phone_number},
                format="json",
            )

    def test_authenticated_user_can_request_phone_otp(self):
        response = self.request_test_otp()

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertTrue(
            PhoneVerification.objects.filter(
                user=self.user,
                phone_number=self.phone_number,
                verified_at__isnull=True,
            ).exists()
        )

        self.assertEqual(response.data["expires_in"], 300)

    def test_unauthenticated_user_cannot_request_otp(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.request_url,
            {"phone_number": self.phone_number},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_requesting_new_otp_invalidates_previous_otp(self):
        old_verification = self.generate_test_otp(self.user)

        self.request_test_otp()

        self.assertFalse(
            PhoneVerification.objects.filter(
                pk=old_verification.pk
            ).exists()
        )

        self.assertTrue(
            PhoneVerification.objects.filter(
                user=self.user,
                verified_at__isnull=True,
            ).exists()
        )
        
    def test_phone_number_cannot_be_used_by_another_user(self):
        User.objects.create_user(
            email="another@example.com",
            password="StrongPassword#2026!",
            phone_number=self.phone_number,
        )

        response = self.client.post(
            self.request_url,
            {"phone_number": self.phone_number},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_successful_otp_verification_marks_phone_verified(self):
        self.request_test_otp()

        response = self.client.post(
            self.verify_url,
            {"otp": self.otp},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.user.refresh_from_db()

        self.assertTrue(self.user.is_phone_verified)

        verification = PhoneVerification.objects.get(
            user=self.user,
        )

        self.assertIsNotNone(verification.verified_at)

    def test_incorrect_otp_is_rejected(self):
        self.request_test_otp()

        response = self.client.post(
            self.verify_url,
            {"otp": "999999"},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        verification = PhoneVerification.objects.get(
            user=self.user,
        )

        self.assertEqual(verification.attempts, 1)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_phone_verified)

    def test_expired_otp_is_rejected(self):
        self.request_test_otp()

        verification = PhoneVerification.objects.get(
            user=self.user,
        )

        verification.expires_at = timezone.now() - timedelta(minutes=1)
        verification.save(update_fields=["expires_at"])

        response = self.client.post(
            self.verify_url,
            {"otp": self.otp},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_phone_verified)

    def test_otp_is_rejected_after_five_failed_attempts(self):
        self.request_test_otp()

        verification = PhoneVerification.objects.get(
            user=self.user,
        )

        verification.attempts = 5
        verification.save(update_fields=["attempts"])

        response = self.client.post(
            self.verify_url,
            {"otp": self.otp},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_429_TOO_MANY_REQUESTS,
        )

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_phone_verified)

    def test_invalid_otp_format_is_rejected(self):
        self.request_test_otp()

        invalid_otps = [
            "12345",
            "1234567",
            "abcdef",
            "12ab56",
        ]

        for otp in invalid_otps:
            with self.subTest(otp=otp):
                response = self.client.post(
                    self.verify_url,
                    {"otp": otp},
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

    def test_phone_verification_requires_an_otp_request(self):
        response = self.client.post(
            self.verify_url,
            {"otp": self.otp},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_changed_phone_number_cannot_use_old_otp(self):
        self.request_test_otp()

        self.user.phone_number = "+2348098765432"
        self.user.save(update_fields=["phone_number"])

        response = self.client.post(
            self.verify_url,
            {"otp": self.otp},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_phone_verified)


class PRDKYCOnboardingTests(APITestCase):
    """
    PRD onboarding tests covering identity verification.

    Covers:
    - Email and phone verification prerequisites.
    - Profile completion prerequisites.
    - BVN/NIN submission.
    - Provider responses.
    - KYC status handling.
    - Document number protection.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="customer@example.com",
            password="StrongPassword#2026!",
            first_name="Daniel",
            last_name="Akpa",
            is_email_verified=True,
            is_phone_verified=True,
        )

        self.client.force_authenticate(user=self.user)

        self.kyc_url = "/api/auth/kyc/submit/"

        self.valid_kyc_data = {
            "document_type": "BVN",
            "document_number": "12345678901",
            "date_of_birth": "2000-01-15",
        }

        self.provider_result = {
            "found": True,
            "verified": True,
            "recommendation": "accept",
        }

    def mock_provider(self, result=None):
        provider = Mock()
        provider.verify_identity.return_value = (
            result or self.provider_result
        )
        return provider

    def test_kyc_submission_requires_verified_email(self):
        self.user.is_email_verified = False
        self.user.save(update_fields=["is_email_verified"])

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.assertFalse(
            KYCVerification.objects.filter(user=self.user).exists()
        )

    def test_kyc_submission_requires_verified_phone(self):
        self.user.is_phone_verified = False
        self.user.save(update_fields=["is_phone_verified"])

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.assertFalse(
            KYCVerification.objects.filter(user=self.user).exists()
        )

    def test_kyc_submission_requires_completed_profile(self):
        self.user.first_name = ""
        self.user.save(update_fields=["first_name"])

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertFalse(
            KYCVerification.objects.filter(user=self.user).exists()
        )

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_user_can_submit_bvn_for_verification(self, provider_class):
        provider_class.return_value = self.mock_provider()

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            response.data["status"],
            KYCVerification.Status.APPROVED,
        )

        self.assertEqual(
            response.data["document_type"],
            "BVN",
        )

        self.assertEqual(
            response.data["masked_document_number"],
            "*******8901",
        )

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_user_can_submit_nin_for_verification(self, provider_class):
        provider_class.return_value = self.mock_provider()

        data = self.valid_kyc_data.copy()
        data["document_type"] = "NIN"

        response = self.client.post(
            self.kyc_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            response.data["document_type"],
            "NIN",
        )

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_pending_provider_result_creates_pending_kyc(self, provider_class):
        provider_class.return_value = self.mock_provider({
            "found": True,
            "verified": False,
            "recommendation": "review",
        })

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.data["status"],
            KYCVerification.Status.PENDING,
        )

        verification = KYCVerification.objects.get(user=self.user)

        self.assertEqual(
            verification.status,
            KYCVerification.Status.PENDING,
        )

        self.assertIsNone(verification.reviewed_at)

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_rejected_provider_result_creates_rejected_kyc(
        self,
        provider_class,
    ):
        provider_class.return_value = self.mock_provider({
            "found": True,
            "verified": False,
            "recommendation": "reject",
        })

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.data["status"],
            KYCVerification.Status.REJECTED,
        )

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_identity_not_found_is_rejected(self, provider_class):
        provider_class.return_value = self.mock_provider({
            "found": False,
            "verified": False,
            "recommendation": "reject",
        })

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.data["status"],
            KYCVerification.Status.REJECTED,
        )

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_kyc_provider_failure_returns_service_unavailable(
        self,
        provider_class,
    ):
        provider = Mock()
        provider.verify_identity.side_effect = KYCProviderError(
            "Provider unavailable."
        )
        provider_class.return_value = provider

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )

        self.assertFalse(
            KYCVerification.objects.filter(user=self.user).exists()
        )

    @patch("users.kyc_views.NinjaKYCProvider")
    def test_raw_identity_document_number_is_not_returned(
        self,
        provider_class,
    ):
        provider_class.return_value = self.mock_provider()

        response = self.client.post(
            self.kyc_url,
            self.valid_kyc_data,
            format="json",
        )

        self.assertNotIn(
            "12345678901",
            str(response.data),
        )

        verification = KYCVerification.objects.get(user=self.user)

        self.assertEqual(
            verification.masked_document_number,
            "*******8901",
        )

    def test_invalid_document_number_is_rejected(self):
        invalid_numbers = [
            "12345",
            "123456789012",
            "abcdefghijk",
        ]

        for number in invalid_numbers:
            with self.subTest(number=number):
                data = self.valid_kyc_data.copy()
                data["document_number"] = number

                response = self.client.post(
                    self.kyc_url,
                    data,
                    format="json",
                )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

    def test_invalid_document_type_is_rejected(self):
        data = self.valid_kyc_data.copy()
        data["document_type"] = "PASSPORT"

        response = self.client.post(
            self.kyc_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )