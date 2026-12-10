from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from finance.models import Beneficiary, SplitRule, Wallet


User = get_user_model()


class PRDSplitRuleModelTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="split_user@example.com",
            password="TestPassword123!",
        )

        self.other_user = User.objects.create_user(
            email="other_split_user@example.com",
            password="TestPassword123!",
        )

        self.wallet = Wallet.objects.create(
            user=self.user,
            name="Savings",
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

        self.other_beneficiary = Beneficiary.objects.create(
            user=self.other_user,
            name="Jane Doe",
            bank_name="Example Bank",
            bank_code="001",
            account_number="9876543210",
        )

    def create_rule(self, **kwargs):
        defaults = {
            "user": self.user,
            "wallet": self.wallet,
            "method": SplitRule.Method.FIXED,
            "amount_minor": 50000,
            "priority": 1,
        }
        defaults.update(kwargs)

        return SplitRule.objects.create(**defaults)

    def test_user_can_create_fixed_split_rule(self):
        rule = self.create_rule()

        self.assertEqual(rule.method, SplitRule.Method.FIXED)
        self.assertEqual(rule.amount_minor, 50000)
        self.assertIsNone(rule.percentage)

    def test_user_can_create_percentage_split_rule(self):
        rule = self.create_rule(
            method=SplitRule.Method.PERCENTAGE,
            amount_minor=None,
            percentage=Decimal("25.00"),
        )

        self.assertEqual(rule.percentage, Decimal("25.00"))
        self.assertIsNone(rule.amount_minor)

    def test_split_rule_defaults_to_active(self):
        rule = self.create_rule()

        self.assertTrue(rule.is_active)

    def test_split_rule_can_be_deactivated(self):
        rule = self.create_rule(is_active=False)

        self.assertFalse(rule.is_active)

    def test_split_rule_can_target_beneficiary(self):
        rule = self.create_rule(
            wallet=None,
            beneficiary=self.beneficiary,
        )

        self.assertEqual(rule.beneficiary, self.beneficiary)

    def test_split_rule_rejects_missing_destination(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(wallet=None)

    def test_split_rule_rejects_both_destinations(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(
                    beneficiary=self.beneficiary,
                )

    def test_split_rule_rejects_zero_fixed_amount(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(amount_minor=0)

    def test_split_rule_rejects_negative_fixed_amount(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(amount_minor=-100)

    def test_split_rule_rejects_fixed_amount_with_percentage(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(
                    percentage=Decimal("20.00"),
                )

    def test_split_rule_rejects_zero_percentage(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(
                    method=SplitRule.Method.PERCENTAGE,
                    amount_minor=None,
                    percentage=Decimal("0"),
                )

    def test_split_rule_rejects_percentage_above_100(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(
                    method=SplitRule.Method.PERCENTAGE,
                    amount_minor=None,
                    percentage=Decimal("100.01"),
                )

    def test_split_rule_rejects_percentage_with_fixed_amount(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(
                    method=SplitRule.Method.PERCENTAGE,
                    percentage=Decimal("20.00"),
                )

    def test_split_rule_rejects_priority_below_one(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(priority=0)

    def test_split_rule_rejects_priority_above_ten(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(priority=11)

    def test_one_wallet_cannot_have_multiple_split_rules(self):
        self.create_rule()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(priority=2)

    def test_one_beneficiary_cannot_have_multiple_split_rules(self):
        self.create_rule(
            wallet=None,
            beneficiary=self.beneficiary,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_rule(
                    wallet=None,
                    beneficiary=self.beneficiary,
                    priority=2,
                )

    def test_different_wallets_can_have_separate_rules(self):
        first = self.create_rule()

        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Travel",
        )

        second = self.create_rule(
            wallet=second_wallet,
            priority=2,
        )

        self.assertNotEqual(first.wallet, second.wallet)

    def test_rule_rejects_wallet_belonging_to_another_user(self):
        rule = SplitRule(
            user=self.user,
            wallet=self.other_wallet,
            method=SplitRule.Method.FIXED,
            amount_minor=50000,
            priority=1,
        )

        with self.assertRaises(ValidationError):
            rule.full_clean()

    def test_rule_rejects_beneficiary_belonging_to_another_user(self):
        rule = SplitRule(
            user=self.user,
            wallet=None,
            beneficiary=self.other_beneficiary,
            method=SplitRule.Method.FIXED,
            amount_minor=50000,
            priority=1,
        )

        with self.assertRaises(ValidationError):
            rule.full_clean()

    def test_split_rules_are_ordered_by_priority(self):
        second_wallet = Wallet.objects.create(
            user=self.user,
            name="Travel",
        )

        third_wallet = Wallet.objects.create(
            user=self.user,
            name="Emergency",
        )

        self.create_rule(
            wallet=second_wallet,
            priority=3,
        )

        self.create_rule(
            wallet=third_wallet,
            priority=2,
        )

        self.create_rule(
            priority=1,
        )

        rules = list(SplitRule.objects.filter(user=self.user))

        self.assertEqual(
            [rule.priority for rule in rules],
            [1, 2, 3],
        )

    def test_split_rule_string_representation(self):
        rule = self.create_rule()

        self.assertEqual(
            str(rule),
            f"Split rule {rule.pk} - Priority 1",
        )