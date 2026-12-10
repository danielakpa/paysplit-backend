from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from users.models import KYCVerification


User = get_user_model()


class KYCAdministrationTests(TestCase):

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            email="admin@paysplit.test",
            password="TestPassword123!",
        )

        self.customer = User.objects.create_user(
            email="customer@paysplit.test",
            password="TestPassword123!",
        )

        self.kyc = KYCVerification.objects.create(
            user=self.customer,
            document_type=KYCVerification.DocumentType.BVN,
            masked_document_number="*******1234",
            provider="Ninja",
            provider_reference="test-reference-001",
            status=KYCVerification.Status.PENDING,
        )

        self.review_url = reverse(
            "admin:users_kycverification_review",
            args=[self.kyc.pk],
        )

        self.changelist_url = reverse(
            "admin:users_kycverification_changelist"
        )

        self.client.force_login(self.admin_user)

    def test_admin_can_approve_pending_kyc(self):
        response = self.client.post(
            self.review_url,
            {"decision": "APPROVE"},
        )

        self.assertRedirects(response, self.changelist_url)

        self.kyc.refresh_from_db()

        self.assertEqual(
            self.kyc.status,
            KYCVerification.Status.APPROVED,
        )
        self.assertEqual(self.kyc.reviewed_by, self.admin_user)
        self.assertIsNotNone(self.kyc.reviewed_at)
        self.assertEqual(self.kyc.rejection_reason, "")

    def test_admin_can_reject_pending_kyc(self):
        reason = "Identity details could not be verified."

        response = self.client.post(
            self.review_url,
            {
                "decision": "REJECT",
                "rejection_reason": reason,
            },
        )

        self.assertRedirects(response, self.changelist_url)

        self.kyc.refresh_from_db()

        self.assertEqual(
            self.kyc.status,
            KYCVerification.Status.REJECTED,
        )
        self.assertEqual(self.kyc.rejection_reason, reason)
        self.assertEqual(self.kyc.reviewed_by, self.admin_user)
        self.assertIsNotNone(self.kyc.reviewed_at)

    def test_rejection_requires_a_reason(self):
        response = self.client.post(
            self.review_url,
            {
                "decision": "REJECT",
                "rejection_reason": "   ",
            },
        )

        self.assertRedirects(response, self.review_url)

        self.kyc.refresh_from_db()

        self.assertEqual(
            self.kyc.status,
            KYCVerification.Status.PENDING,
        )
        self.assertIsNone(self.kyc.reviewed_by)
        self.assertIsNone(self.kyc.reviewed_at)

    def test_invalid_decision_is_rejected(self):
        response = self.client.post(
            self.review_url,
            {"decision": "INVALID"},
        )

        self.assertRedirects(response, self.review_url)

        self.kyc.refresh_from_db()

        self.assertEqual(
            self.kyc.status,
            KYCVerification.Status.PENDING,
        )

    def test_already_reviewed_application_cannot_be_changed(self):
        self.kyc.status = KYCVerification.Status.APPROVED
        self.kyc.reviewed_by = self.admin_user
        self.kyc.reviewed_at = timezone.now()
        self.kyc.save()

        response = self.client.post(
            self.review_url,
            {
                "decision": "REJECT",
                "rejection_reason": "Trying to change the decision.",
            },
        )

        self.assertRedirects(response, self.changelist_url)

        self.kyc.refresh_from_db()

        self.assertEqual(
            self.kyc.status,
            KYCVerification.Status.APPROVED,
        )

    def test_staff_without_kyc_permission_cannot_review(self):
        staff_user = User.objects.create_user(
            email="staff@paysplit.test",
            password="TestPassword123!",
            is_staff=True,
        )

        self.client.force_login(staff_user)

        response = self.client.post(
            self.review_url,
            {"decision": "APPROVE"},
        )

        self.assertEqual(response.status_code, 403)

        self.kyc.refresh_from_db()

        self.assertEqual(
            self.kyc.status,
            KYCVerification.Status.PENDING,
        )

    def test_admin_can_open_pending_review_page(self):
        response = self.client.get(self.review_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Review KYC Application")
        self.assertContains(response, "*******1234")

    def test_already_reviewed_application_has_no_review_page(self):
        self.kyc.status = KYCVerification.Status.REJECTED
        self.kyc.save()

        response = self.client.get(self.review_url)

        self.assertRedirects(response, self.changelist_url)