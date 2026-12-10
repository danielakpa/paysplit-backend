from django.db.models.deletion import ProtectedError
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from finance.models import (
    LedgerAccount, LedgerEntry, LedgerTransaction, SplitRule, Wallet,
)

User = get_user_model()


class WalletModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="wallet@example.com", password="StrongPass123!")
        self.other = User.objects.create_user(email="other@example.com", password="StrongPass123!")

    def test_wallet_category_and_target_are_stored(self):
        wallet = Wallet.objects.create(user=self.user, name="Rent", category=Wallet.Category.RENT, target_amount_minor=5000000)
        self.assertEqual(wallet.category, Wallet.Category.RENT)
        self.assertEqual(wallet.target_amount_minor, 5000000)

    def test_wallet_names_are_unique_per_user(self):
        Wallet.objects.create(user=self.user, name="Savings")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Wallet.objects.create(user=self.user, name="Savings")

    def test_different_users_can_use_same_wallet_name(self):
        Wallet.objects.create(user=self.user, name="Savings")
        Wallet.objects.create(user=self.other, name="Savings")
        self.assertEqual(Wallet.objects.filter(name="Savings").count(), 2)


class WalletAPITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="apiwallet@example.com", password="StrongPass123!")
        self.other = User.objects.create_user(email="otherapi@example.com", password="StrongPass123!")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.list_url = "/api/finance/wallets/"

    def create_wallet(self, **overrides):
        data = {"name": "Emergency Fund", "category": "EMERGENCY", "target_amount_minor": 2500000, "description": "Emergency savings"}
        data.update(overrides)
        return self.client.post(self.list_url, data, format="json")

    def test_wallet_endpoints_require_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 401)

    def test_create_wallet_creates_customer_owned_ledger_account(self):
        response = self.create_wallet()
        self.assertEqual(response.status_code, 201, response.data)
        wallet = Wallet.objects.get(pk=response.data["id"])
        self.assertEqual(wallet.user, self.user)
        self.assertIsNotNone(wallet.ledger_account_id)
        self.assertEqual(wallet.ledger_account.user, self.user)
        self.assertEqual(wallet.ledger_account.account_type, LedgerAccount.AccountType.WALLET)
        self.assertEqual(wallet.ledger_account.normal_balance, LedgerAccount.NormalBalance.CREDIT)

    def test_new_wallet_starts_with_zero_ledger_balance(self):
        response = self.create_wallet()
        wallet = Wallet.objects.get(pk=response.data["id"])
        from finance.services.ledger import LedgerService
        self.assertEqual(LedgerService.get_account_balance(wallet.ledger_account_id), 0)

    def test_category_is_required(self):
        response = self.client.post(self.list_url, {"name": "No Category"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("category", response.data)

    def test_invalid_target_amount_is_rejected(self):
        response = self.create_wallet(target_amount_minor=0)
        self.assertEqual(response.status_code, 400)

    def test_duplicate_name_is_rejected(self):
        self.assertEqual(self.create_wallet().status_code, 201)
        response = self.create_wallet()
        self.assertEqual(response.status_code, 400)

    def test_list_only_returns_current_users_wallets(self):
        self.create_wallet()
        Wallet.objects.create(user=self.other, name="Private", category=Wallet.Category.OTHER)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["name"], "Emergency Fund")

    def test_retrieve_wallet_summary(self):
        created = self.create_wallet()
        response = self.client.get(f"{self.list_url}{created.data['id']}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["balance_minor"], 0)
        self.assertEqual(response.data["target_progress_percent"], 0)
        self.assertEqual(response.data["category"], "EMERGENCY")

    def test_cannot_retrieve_another_users_wallet(self):
        wallet = Wallet.objects.create(user=self.other, name="Other", category=Wallet.Category.OTHER)
        response = self.client.get(f"{self.list_url}{wallet.id}/")
        self.assertEqual(response.status_code, 404)

    def test_update_wallet_details(self):
        created = self.create_wallet()
        response = self.client.patch(f"{self.list_url}{created.data['id']}/", {"name": "New Name", "category": "RENT"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        wallet = Wallet.objects.get(pk=created.data["id"])
        self.assertEqual(wallet.name, "New Name")
        self.assertEqual(wallet.category, "RENT")

    def test_cannot_update_another_users_wallet(self):
        wallet = Wallet.objects.create(user=self.other, name="Other", category=Wallet.Category.OTHER)
        response = self.client.patch(f"{self.list_url}{wallet.id}/", {"name": "Hijacked"}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_empty_wallet_without_history_can_be_deleted(self):
        created = self.create_wallet()
        response = self.client.delete(f"{self.list_url}{created.data['id']}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Wallet.objects.filter(pk=created.data["id"]).exists())

    def test_wallet_with_ledger_history_cannot_be_deleted(self):
        created = self.create_wallet()
        wallet = Wallet.objects.get(pk=created.data["id"])
        system = LedgerAccount.objects.create(name="Test clearing", account_type=LedgerAccount.AccountType.PLATFORM_CLEARING, currency="NGN", normal_balance=LedgerAccount.NormalBalance.DEBIT, is_system=True)
        tx = LedgerTransaction.objects.create(reference="wallet-test-ref", idempotency_key="wallet-test-idem", transaction_type=LedgerTransaction.TransactionType.WALLET_ALLOCATION)
        LedgerEntry.objects.create(transaction=tx, account=wallet.ledger_account, direction=LedgerEntry.Direction.CREDIT, amount_minor=100)
        LedgerEntry.objects.create(transaction=tx, account=system, direction=LedgerEntry.Direction.DEBIT, amount_minor=100)
        response = self.client.delete(f"{self.list_url}{wallet.id}/")
        self.assertEqual(response.status_code, 409)

    def test_wallet_with_split_rule_cannot_be_deleted(self):
        created = self.create_wallet()
        wallet = Wallet.objects.get(pk=created.data["id"])
        SplitRule.objects.create(user=self.user, wallet=wallet, method=SplitRule.Method.FIXED, amount_minor=1000, priority=1)
        response = self.client.delete(f"{self.list_url}{wallet.id}/")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Wallet.objects.filter(pk=wallet.pk).exists())


# Retained original model regression tests from the supplied project.
class PRDWalletModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="wallet_user@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="other_wallet_user@example.com",
            password="TestPassword123!",
        )

    def create_wallet(self, **kwargs):
        defaults = {
            "user": self.user,
            "name": "Emergency Savings",
        }
        defaults.update(kwargs)
        return Wallet.objects.create(**defaults)

    def create_wallet_ledger(self, user=None, currency="NGN"):
        return LedgerAccount.objects.create(
            user=user or self.user,
            name="Wallet Ledger",
            account_type=LedgerAccount.AccountType.WALLET,
            currency=currency,
            normal_balance=LedgerAccount.NormalBalance.CREDIT,
        )

    def test_user_can_create_wallet(self):
        wallet = self.create_wallet()

        self.assertEqual(wallet.user, self.user)
        self.assertEqual(wallet.name, "Emergency Savings")
        self.assertEqual(wallet.status, Wallet.Status.ACTIVE)

    def test_wallet_defaults_to_ngn(self):
        wallet = self.create_wallet()

        self.assertEqual(wallet.currency, "NGN")

    def test_wallet_description_is_optional(self):
        wallet = self.create_wallet()

        self.assertEqual(wallet.description, "")

    def test_wallet_can_store_description(self):
        wallet = self.create_wallet(
            description="Money reserved for emergencies."
        )

        self.assertEqual(
            wallet.description,
            "Money reserved for emergencies.",
        )

    def test_wallet_can_use_supported_statuses(self):
        for wallet_status in Wallet.Status.values:
            with self.subTest(status=wallet_status):
                wallet = self.create_wallet(
                    name=f"Wallet {wallet_status}",
                    status=wallet_status,
                )

                self.assertEqual(wallet.status, wallet_status)

    def test_user_cannot_create_duplicate_wallet_names(self):
        self.create_wallet(name="Savings")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_wallet(name="Savings")

    def test_different_users_can_have_wallets_with_same_name(self):
        first_wallet = self.create_wallet(name="Savings")

        second_wallet = self.create_wallet(
            user=self.other_user,
            name="Savings",
        )

        self.assertEqual(first_wallet.name, second_wallet.name)
        self.assertNotEqual(first_wallet.user, second_wallet.user)

    def test_wallet_can_be_linked_to_ledger_account(self):
        ledger = self.create_wallet_ledger()

        wallet = self.create_wallet(ledger_account=ledger)

        self.assertEqual(wallet.ledger_account, ledger)

    def test_wallet_can_exist_without_ledger_account(self):
        wallet = self.create_wallet()

        self.assertIsNone(wallet.ledger_account)

    def test_one_ledger_account_cannot_be_linked_to_multiple_wallets(self):
        ledger = self.create_wallet_ledger()

        self.create_wallet(
            name="First Wallet",
            ledger_account=ledger,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_wallet(
                    name="Second Wallet",
                    ledger_account=ledger,
                )

    def test_wallet_cannot_be_deleted_by_deleting_its_user(self):
        self.create_wallet()

        with self.assertRaises(ProtectedError):
            self.user.delete()

    def test_wallet_cannot_be_deleted_by_deleting_its_ledger(self):
        ledger = self.create_wallet_ledger()
        self.create_wallet(ledger_account=ledger)

        with self.assertRaises(ProtectedError):
            ledger.delete()

    def test_wallet_string_representation(self):
        wallet = self.create_wallet()

        self.assertEqual(
            str(wallet),
            "Emergency Savings - wallet_user@example.com",
        )