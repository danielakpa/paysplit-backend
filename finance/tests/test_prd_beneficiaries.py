from django.contrib.auth import get_user_model
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from rest_framework.test import APITestCase
from rest_framework import status

from finance.models import Beneficiary, SplitRule

User = get_user_model()


class PRDBeneficiaryModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="beneficiary_user@example.com", password="TestPassword123!")
        self.other_user = User.objects.create_user(email="other_beneficiary@example.com", password="TestPassword123!")

    def create_beneficiary(self, **kwargs):
        defaults = {
            "user": self.user,
            "name": "John Doe",
            "category": "Household",
            "narration": "Monthly support",
            "bank_name": "Example Bank",
            "bank_code": "001",
            "account_number": "0123456789",
        }
        defaults.update(kwargs)
        return Beneficiary.objects.create(**defaults)

    def test_user_can_create_beneficiary(self):
        beneficiary = self.create_beneficiary()
        self.assertEqual(beneficiary.user, self.user)
        self.assertEqual(beneficiary.name, "John Doe")
        self.assertEqual(beneficiary.bank_name, "Example Bank")

    def test_beneficiary_defaults_to_pending_status(self):
        self.assertEqual(self.create_beneficiary().status, Beneficiary.Status.PENDING)

    def test_beneficiary_defaults_to_ngn(self):
        self.assertEqual(self.create_beneficiary().currency, "NGN")

    def test_beneficiary_account_name_is_optional(self):
        self.assertEqual(self.create_beneficiary().account_name, "")

    def test_beneficiary_can_store_verified_account_name(self):
        self.assertEqual(self.create_beneficiary(account_name="JOHN DOE").account_name, "JOHN DOE")

    def test_beneficiary_can_use_supported_statuses(self):
        for value in Beneficiary.Status.values:
            with self.subTest(status=value):
                self.assertEqual(self.create_beneficiary(name=f"Beneficiary {value}", status=value).status, value)

    def test_beneficiary_can_store_provider_reference(self):
        self.assertEqual(self.create_beneficiary(provider_reference="provider-ref-123").provider_reference, "provider-ref-123")

    def test_provider_reference_is_optional(self):
        self.assertEqual(self.create_beneficiary().provider_reference, "")

    def test_account_number_is_stored_as_string(self):
        self.assertEqual(self.create_beneficiary(account_number="0012345678").account_number, "0012345678")

    def test_different_users_can_have_beneficiaries_with_same_name(self):
        first = self.create_beneficiary(name="John Doe")
        second = self.create_beneficiary(user=self.other_user, name="John Doe")
        self.assertEqual(first.name, second.name)
        self.assertNotEqual(first.user, second.user)

    def test_beneficiary_cannot_be_deleted_by_deleting_its_user(self):
        self.create_beneficiary()
        with self.assertRaises(ProtectedError):
            self.user.delete()

    def test_beneficiary_string_representation(self):
        self.assertEqual(str(self.create_beneficiary()), "John Doe - Example Bank")

    def test_category_and_narration_are_stored(self):
        item = self.create_beneficiary(category="Rent", narration="December rent")
        self.assertEqual(item.category, "Rent")
        self.assertEqual(item.narration, "December rent")


class PRDBeneficiaryAPITests(APITestCase):
    list_url = "/api/finance/beneficiaries/"

    def setUp(self):
        self.user = User.objects.create_user(email="api_beneficiary@example.com", password="TestPassword123!")
        self.other_user = User.objects.create_user(email="other_api_beneficiary@example.com", password="TestPassword123!")
        self.client.force_authenticate(user=self.user)
        self.payload = {
            "name": "Rent Recipient",
            "category": "Rent",
            "narration": "Monthly rent payment",
            "bank_name": "Example Bank",
            "bank_code": "001",
            "account_number": "0123456789",
            "currency": "NGN",
        }

    def test_list_requires_authentication(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.list_url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_customer_can_create_beneficiary(self):
        response = self.client.post(self.list_url, self.payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        item = Beneficiary.objects.get(pk=response.data["id"])
        self.assertEqual(item.user, self.user)
        self.assertEqual(item.status, Beneficiary.Status.PENDING)
        self.assertEqual(item.category, "Rent")
        self.assertEqual(item.narration, "Monthly rent payment")

    def test_create_masks_account_number_in_response(self):
        response = self.client.post(self.list_url, self.payload, format="json")
        self.assertEqual(response.data["account_number"], "******6789")
        self.assertNotIn("0123456789", str(response.data))

    def test_create_rejects_missing_category(self):
        payload = dict(self.payload)
        payload.pop("category")
        self.assertEqual(self.client.post(self.list_url, payload, format="json").status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_rejects_invalid_account_number(self):
        payload = dict(self.payload, account_number="12AB")
        self.assertEqual(self.client.post(self.list_url, payload, format="json").status_code, status.HTTP_400_BAD_REQUEST)

    def test_customer_can_list_only_own_beneficiaries(self):
        own = Beneficiary.objects.create(user=self.user, **self.payload)
        Beneficiary.objects.create(user=self.other_user, **self.payload)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([x["id"] for x in response.data], [own.id])

    def test_customer_can_retrieve_own_beneficiary(self):
        item = Beneficiary.objects.create(user=self.user, **self.payload)
        response = self.client.get(f"{self.list_url}{item.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["category"], "Rent")

    def test_customer_cannot_retrieve_another_customers_beneficiary(self):
        item = Beneficiary.objects.create(user=self.other_user, **self.payload)
        self.assertEqual(self.client.get(f"{self.list_url}{item.id}/").status_code, status.HTTP_404_NOT_FOUND)

    def test_customer_can_update_beneficiary_details(self):
        item = Beneficiary.objects.create(user=self.user, **self.payload)
        response = self.client.patch(f"{self.list_url}{item.id}/", {"name": "Updated Name", "narration": "Updated"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        item.refresh_from_db()
        self.assertEqual(item.name, "Updated Name")
        self.assertEqual(item.narration, "Updated")

    def test_account_number_change_resets_verification(self):
        item = Beneficiary.objects.create(user=self.user, status=Beneficiary.Status.VERIFIED, account_name="JOHN", provider_reference="verified-ref", **self.payload)
        response = self.client.patch(f"{self.list_url}{item.id}/", {"account_number": "9876543210"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        item.refresh_from_db()
        self.assertEqual(item.status, Beneficiary.Status.PENDING)
        self.assertEqual(item.account_name, "")
        self.assertEqual(item.provider_reference, "")

    def test_customer_cannot_change_verification_status(self):
        item = Beneficiary.objects.create(user=self.user, **self.payload)
        response = self.client.patch(f"{self.list_url}{item.id}/", {"status": "VERIFIED"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item.refresh_from_db()
        self.assertEqual(item.status, Beneficiary.Status.PENDING)

    def test_customer_can_delete_unlinked_beneficiary(self):
        item = Beneficiary.objects.create(user=self.user, **self.payload)
        self.assertEqual(self.client.delete(f"{self.list_url}{item.id}/").status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Beneficiary.objects.filter(pk=item.pk).exists())

    def test_customer_cannot_delete_beneficiary_linked_to_split_rule(self):
        item = Beneficiary.objects.create(user=self.user, **self.payload)
        SplitRule.objects.create(user=self.user, beneficiary=item, method=SplitRule.Method.FIXED, amount_minor=10000, priority=1)
        response = self.client.delete(f"{self.list_url}{item.id}/")
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(Beneficiary.objects.filter(pk=item.pk).exists())

    def test_customer_cannot_delete_another_customers_beneficiary(self):
        item = Beneficiary.objects.create(user=self.other_user, **self.payload)
        self.assertEqual(self.client.delete(f"{self.list_url}{item.id}/").status_code, status.HTTP_404_NOT_FOUND)
