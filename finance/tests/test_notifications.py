from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from rest_framework.test import APIClient

from finance.models import Notification
from finance.services.notifications import create_notification


User = get_user_model()


class NotificationTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="notification@example.com",
            password="TestPassword123!",
            first_name="Notification",
            last_name="Test",
            country="NG",
        )

        self.other_user = User.objects.create_user(
            email="other@example.com",
            password="TestPassword123!",
            first_name="Other",
            last_name="User",
            country="NG",
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def create_test_notification(self, dedupe_key="test-event-1"):
        return create_notification(
            user=self.user,
            event_type=Notification.EventType.SPLIT_COMPLETED,
            title="Test notification",
            message="This is a test notification.",
            dedupe_key=dedupe_key,
            send_email=False,
        )

    def test_create_notification(self):
        notification = self.create_test_notification()

        self.assertIsNotNone(notification.pk)
        self.assertFalse(notification.is_read)

    def test_duplicate_notification_is_not_created(self):
        first = self.create_test_notification()
        second = self.create_test_notification()

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            Notification.objects.filter(user=self.user).count(),
            1,
        )

    def test_list_notifications(self):
        self.create_test_notification()

        response = self.client.get(
            reverse("notification-list")
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["unread_count"], 1)

    def test_unread_count(self):
        self.create_test_notification()

        response = self.client.get(
            reverse("notification-unread-count")
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["unread_count"], 1)

    def test_mark_notification_read(self):
        notification = self.create_test_notification()

        response = self.client.patch(
            reverse(
                "notification-mark-read",
                kwargs={"notification_id": notification.pk},
            )
        )

        self.assertEqual(response.status_code, 200)

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertIsNotNone(notification.read_at)

    def test_user_cannot_read_another_users_notification(self):
        notification = create_notification(
            user=self.other_user,
            event_type=Notification.EventType.SPLIT_COMPLETED,
            title="Private notification",
            message="This belongs to another user.",
            dedupe_key="other-user-event",
            send_email=False,
        )

        response = self.client.patch(
            reverse(
                "notification-mark-read",
                kwargs={"notification_id": notification.pk},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_mark_all_notifications_read(self):
        self.create_test_notification("event-1")
        self.create_test_notification("event-2")

        response = self.client.post(
            reverse("notification-mark-all-read")
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["updated_count"], 2)

        self.assertEqual(
            Notification.objects.filter(
                user=self.user,
                is_read=False,
            ).count(),
            0,
        )

    def test_notification_endpoints_require_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(
            reverse("notification-list")
        )

        self.assertIn(response.status_code, [401, 403])
