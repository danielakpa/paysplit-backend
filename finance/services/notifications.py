import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from finance.models import Notification

logger = logging.getLogger(__name__)


def create_notification(
    user,
    event_type,
    title,
    message,
    metadata=None,
    dedupe_key="",
    send_email=True,
):
    """
    Create an in-app notification once.

    Email is scheduled after the surrounding database transaction commits.
    Email errors never interrupt financial processing.
    """

    if not user or not user.pk:
        return None

    try:
        notification, created = Notification.objects.get_or_create(
            user=user,
            dedupe_key=dedupe_key,
            defaults={
                "event_type": event_type,
                "title": title,
                "message": message,
                "metadata": metadata or {},
            },
        )
    except IntegrityError:
        if not dedupe_key:
            raise

        notification = Notification.objects.get(
            user=user,
            dedupe_key=dedupe_key,
        )
        created = False

    if created and send_email and user.email:
        notification_id = notification.pk

        transaction.on_commit(
            lambda: send_notification_email(notification_id)
        )

    return notification


def send_notification_email(notification_id):
    try:
        notification = Notification.objects.select_related(
            "user"
        ).get(pk=notification_id)

        if not notification.user.email:
            return False

        send_mail(
            subject=notification.title,
            message=notification.message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[notification.user.email],
            fail_silently=False,
        )

        return True

    except Exception:
        logger.exception(
            "Notification email failed for notification %s.",
            notification_id,
        )
        return False
