from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from rest_framework import status
from rest_framework.test import APIClient

from finance.models import (
    Beneficiary,
    SplitRule,
    Wallet,
)


User = get_user_model()

RULES_URL = "/api/finance/split-rules/"


class PRDSplitRuleAPITests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="rule_api_user@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="other_rule_api_user@example.com",
            password="TestPassword123!",
        )

        self.wallet = Wallet.objects.create(
            user=self.user,
            name="Savings",
        )

        self.second_wallet = Wallet.objects.create(
            user=self.user,
            name="Travel",
        )

        self.other_wallet = Wallet.objects.create(
            user=self.other_user,
            name="Other Savings",
        )

        self.beneficiary = Beneficiary.objects.create(
            user=self.user,
            name="John Doe",
            bank_name="Example Bank",
            bank_code="001",
            account_number="0123456789",
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def create_rule(self, **kwargs):
        defaults = {
            "user": self.user,
            "wallet": self.wallet,
            "method": SplitRule.Method.FIXED,
            "amount_minor": 50000,
            "percentage": None,
            "priority": 1,
        }

        defaults.update(kwargs)

        return SplitRule.objects.create(**defaults)

    def test_customer_can_list_own_rules(self):
        rule = self.create_rule()

        response = self.client.get(RULES_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], rule.id)

    def test_customer_cannot_see_another_users_rules(self):
        SplitRule.objects.create(
            user=self.other_user,
            wallet=self.other_wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=50000,
            priority=1,
        )

        response = self.client.get(RULES_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, [])

    def test_customer_can_create_fixed_rule(self):
        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.wallet.id,
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        rule = SplitRule.objects.get(pk=response.data["id"])

        self.assertEqual(rule.user, self.user)
        self.assertEqual(rule.wallet, self.wallet)
        self.assertEqual(rule.amount_minor, 50000)
        self.assertIsNone(rule.percentage)

    def test_customer_can_create_percentage_rule(self):
        response = self.client.post(
            RULES_URL,
            {
                "beneficiary_id": self.beneficiary.id,
                "method": "PERCENTAGE",
                "amount_minor": None,
                "percentage": "25.00",
                "priority": 2,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        rule = SplitRule.objects.get(pk=response.data["id"])

        self.assertEqual(rule.beneficiary, self.beneficiary)
        self.assertEqual(rule.percentage, Decimal("25.00"))
        self.assertIsNone(rule.amount_minor)

    def test_customer_cannot_create_rule_for_another_users_wallet(self):
        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.other_wallet.id,
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.assertEqual(SplitRule.objects.count(), 0)

    def test_customer_cannot_create_rule_for_another_users_beneficiary(self):
        other_beneficiary = Beneficiary.objects.create(
            user=self.other_user,
            name="Jane Doe",
            bank_name="Example Bank",
            bank_code="001",
            account_number="9876543210",
        )

        response = self.client.post(
            RULES_URL,
            {
                "beneficiary_id": other_beneficiary.id,
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_cannot_submit_user_id(self):
        response = self.client.post(
            RULES_URL,
            {
                "user": self.other_user.id,
                "wallet_id": self.wallet.id,
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_must_select_exactly_one_destination(self):
        response = self.client.post(
            RULES_URL,
            {
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_cannot_select_both_destinations(self):
        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.wallet.id,
                "beneficiary_id": self.beneficiary.id,
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_cannot_create_zero_fixed_amount(self):
        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.wallet.id,
                "method": "FIXED",
                "amount_minor": 0,
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_cannot_create_percentage_above_100(self):
        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.wallet.id,
                "method": "PERCENTAGE",
                "amount_minor": None,
                "percentage": "100.01",
                "priority": 1,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_cannot_create_priority_above_10(self):
        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.wallet.id,
                "method": "FIXED",
                "amount_minor": 50000,
                "priority": 11,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_duplicate_destination_returns_conflict(self):
        self.create_rule()

        response = self.client.post(
            RULES_URL,
            {
                "wallet_id": self.wallet.id,
                "method": "FIXED",
                "amount_minor": 100000,
                "priority": 2,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_409_CONFLICT,
        )

    def test_customer_can_retrieve_own_rule(self):
        rule = self.create_rule()

        response = self.client.get(
            f"{RULES_URL}{rule.id}/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], rule.id)

    def test_customer_cannot_retrieve_another_users_rule(self):
        other_rule = SplitRule.objects.create(
            user=self.other_user,
            wallet=self.other_wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=50000,
            priority=1,
        )

        response = self.client.get(
            f"{RULES_URL}{other_rule.id}/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_customer_can_deactivate_rule(self):
        rule = self.create_rule()

        response = self.client.patch(
            f"{RULES_URL}{rule.id}/",
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        rule.refresh_from_db()
        self.assertFalse(rule.is_active)

    def test_customer_can_reactivate_rule(self):
        rule = self.create_rule(is_active=False)

        response = self.client.patch(
            f"{RULES_URL}{rule.id}/",
            {"is_active": True},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        rule.refresh_from_db()
        self.assertTrue(rule.is_active)

    def test_customer_can_update_fixed_amount(self):
        rule = self.create_rule()

        response = self.client.patch(
            f"{RULES_URL}{rule.id}/",
            {"amount_minor": 100000},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        rule.refresh_from_db()
        self.assertEqual(rule.amount_minor, 100000)

    def test_customer_cannot_change_fixed_rule_to_percentage_without_clearing_amount(self):
        rule = self.create_rule()

        response = self.client.patch(
            f"{RULES_URL}{rule.id}/",
            {
                "method": "PERCENTAGE",
                "percentage": "20.00",
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_customer_can_change_fixed_rule_to_percentage(self):
        rule = self.create_rule()

        response = self.client.patch(
            f"{RULES_URL}{rule.id}/",
            {
                "method": "PERCENTAGE",
                "amount_minor": None,
                "percentage": "20.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        rule.refresh_from_db()

        self.assertEqual(rule.method, SplitRule.Method.PERCENTAGE)
        self.assertIsNone(rule.amount_minor)
        self.assertEqual(rule.percentage, Decimal("20.00"))

    def test_customer_cannot_update_another_users_rule(self):
        other_rule = SplitRule.objects.create(
            user=self.other_user,
            wallet=self.other_wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=50000,
            priority=1,
        )

        response = self.client.patch(
            f"{RULES_URL}{other_rule.id}/",
            {"is_active": False},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

        other_rule.refresh_from_db()
        self.assertTrue(other_rule.is_active)

    def test_customer_can_delete_rule_without_history(self):
        rule = self.create_rule()

        response = self.client.delete(
            f"{RULES_URL}{rule.id}/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.assertFalse(
            SplitRule.objects.filter(pk=rule.id).exists()
        )

    @patch("finance.split_rule_api.SplitAllocation.objects.filter")
    def test_customer_cannot_delete_rule_with_allocation_history(
        self,
        mocked_filter,
    ):
        rule = self.create_rule()

        mocked_filter.return_value.exists.return_value = True

        response = self.client.delete(
            f"{RULES_URL}{rule.id}/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_409_CONFLICT,
        )

        self.assertTrue(
            SplitRule.objects.filter(pk=rule.id).exists()
        )

    def test_customer_cannot_delete_another_users_rule(self):
        other_rule = SplitRule.objects.create(
            user=self.other_user,
            wallet=self.other_wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=50000,
            priority=1,
        )

        response = self.client.delete(
            f"{RULES_URL}{other_rule.id}/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

        self.assertTrue(
            SplitRule.objects.filter(pk=other_rule.id).exists()
        )

    def test_unauthenticated_customer_cannot_list_rules(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(RULES_URL)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )