from django.contrib.auth import get_user_model
from django.urls import reverse

from rest_framework.test import APITestCase

from users.models import KYCVerification

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()


class CustomerProfileTests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="customer@example.com",
            password="StrongPassword123!",
            first_name="Daniel",
            last_name="Akpa",
            country="NG",
            phone_number="+2348012345678",
            is_email_verified=True,
            is_phone_verified=True,
        )

        self.other_user = User.objects.create_user(
            email="other@example.com",
            password="AnotherStrongPassword123!",
            first_name="Other",
            last_name="Customer",
        )

        self.profile_url = reverse("customer-profile")
        self.password_url = reverse("change-password")

        self.client.force_authenticate(user=self.user)

    def test_profile_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 401)

    def test_customer_can_retrieve_own_profile(self):
        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], self.user.email)
        self.assertEqual(response.data["first_name"], "Daniel")
        self.assertEqual(response.data["last_name"], "Akpa")
        self.assertEqual(response.data["country"], "NG")
        self.assertTrue(response.data["is_email_verified"])
        self.assertTrue(response.data["is_phone_verified"])
        self.assertEqual(response.data["kyc_status"], "NOT_SUBMITTED")

    def test_profile_does_not_expose_password(self):
        response = self.client.get(self.profile_url)

        self.assertNotIn("password", response.data)
        self.assertNotIn("password_hash", response.data)

    def test_customer_can_update_first_name(self):
        response = self.client.patch(
            self.profile_url,
            {"first_name": "Updated"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertEqual(self.user.first_name, "Updated")

    def test_customer_can_update_last_name(self):
        response = self.client.patch(
            self.profile_url,
            {"last_name": "Updated"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertEqual(self.user.last_name, "Updated")

    def test_customer_can_update_country(self):
        response = self.client.patch(
            self.profile_url,
            {"country": "us"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertEqual(self.user.country, "US")

    def test_invalid_country_code_is_rejected(self):
        response = self.client.patch(
            self.profile_url,
            {"country": "NGA"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_blank_first_name_is_rejected(self):
        response = self.client.patch(
            self.profile_url,
            {"first_name": "   "},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_email_cannot_be_changed(self):
        response = self.client.patch(
            self.profile_url,
            {"email": "attacker@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.email,
            "customer@example.com",
        )

    def test_phone_number_cannot_be_changed_through_profile(self):
        original_phone = str(self.user.phone_number)

        response = self.client.patch(
            self.profile_url,
            {"phone_number": "+2348098765432"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertEqual(
            str(self.user.phone_number),
            original_phone,
        )

    def test_verification_flags_cannot_be_changed(self):
        response = self.client.patch(
            self.profile_url,
            {
                "is_email_verified": False,
                "is_phone_verified": False,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertTrue(self.user.is_email_verified)
        self.assertTrue(self.user.is_phone_verified)

    def test_first_name_cannot_change_after_kyc_submission(self):
        KYCVerification.objects.create(
            user=self.user,
            document_type=KYCVerification.DocumentType.BVN,
            status=KYCVerification.Status.PENDING,
        )

        response = self.client.patch(
            self.profile_url,
            {"first_name": "Different"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()

        self.assertEqual(self.user.first_name, "Daniel")

    def test_last_name_cannot_change_after_kyc_submission(self):
        KYCVerification.objects.create(
            user=self.user,
            document_type=KYCVerification.DocumentType.BVN,
            status=KYCVerification.Status.PENDING,
        )

        response = self.client.patch(
            self.profile_url,
            {"last_name": "Different"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()

        self.assertEqual(self.user.last_name, "Akpa")

    def test_country_can_change_after_kyc_submission(self):
        KYCVerification.objects.create(
            user=self.user,
            document_type=KYCVerification.DocumentType.BVN,
            status=KYCVerification.Status.PENDING,
        )

        response = self.client.patch(
            self.profile_url,
            {"country": "NG"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

    def test_customer_cannot_access_another_users_profile(self):
        response = self.client.get(self.profile_url)

        self.assertEqual(response.data["email"], self.user.email)
        self.assertNotEqual(
            response.data["email"],
            self.other_user.email,
        )


class CustomerPasswordChangeTests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="password@example.com",
            password="StrongPassword123!",
        )

        self.password_url = reverse("change-password")

        self.client.force_authenticate(user=self.user)

    def test_password_change_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.password_url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_customer_can_change_password(self):
        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "NewStrongPassword456!",
                "confirm_password": "NewStrongPassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password("NewStrongPassword456!")
        )

    def test_incorrect_current_password_is_rejected(self):
        response = self.client.post(
            self.password_url,
            {
                "current_password": "WrongPassword123!",
                "new_password": "NewStrongPassword456!",
                "confirm_password": "NewStrongPassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password("StrongPassword123!")
        )

    def test_password_confirmation_must_match(self):
        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "NewStrongPassword456!",
                "confirm_password": "DifferentPassword789!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "12345678",
                "confirm_password": "12345678",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_new_password_cannot_be_same_as_current(self):
        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "StrongPassword123!",
                "confirm_password": "StrongPassword123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_password_change_does_not_change_email(self):
        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "NewStrongPassword456!",
                "confirm_password": "NewStrongPassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertEqual(
            self.user.email,
            "password@example.com",
        )


    def test_password_change_blacklists_all_refresh_tokens(self):
        first_refresh = RefreshToken.for_user(self.user)
        second_refresh = RefreshToken.for_user(self.user)

        access_token = str(first_refresh.access_token)

        # Use real JWT authentication for this test.
        self.client.force_authenticate(user=None)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )

        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "NewStrongPassword456!",
                "confirm_password": "NewStrongPassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        with self.assertRaises(TokenError):
            first_refresh.check_blacklist()

        with self.assertRaises(TokenError):
            second_refresh.check_blacklist()

    def test_password_change_does_not_blacklist_other_users_tokens(self):
        other_refresh = RefreshToken.for_user(
            User.objects.create_user(
                email="another@example.com",
                password="AnotherStrongPassword123!",
            )
        )

        response = self.client.post(
            self.password_url,
            {
                "current_password": "StrongPassword123!",
                "new_password": "NewStrongPassword456!",
                "confirm_password": "NewStrongPassword456!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        # Another customer's refresh token must remain valid.
        other_refresh.check_blacklist()