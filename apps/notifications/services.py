import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from .models import Notification

logger = logging.getLogger(__name__)


def user_group(user_id):
    return f"user_{user_id}"


def push_to_user(user_id, payload):
    """Best-effort realtime push over Channels; persistence never depends on it."""
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(user_group(user_id), {"type": "notify", "payload": payload})
    except Exception as exc:  # redis down etc.
        logger.warning("Realtime push failed: %s", exc)


def notify(recipients, kind, title, body="", url=""):
    if hasattr(recipients, "pk"):
        recipients = [recipients]
    created = []
    for user in recipients:
        if user is None or not user.is_active:
            continue
        n = Notification.objects.create(recipient=user, kind=kind, title=title[:200], body=body, url=url)
        created.append(n)
        push_to_user(
            user.pk,
            {
                "event": "notification",
                "id": n.pk,
                "kind": kind,
                "title": n.title,
                "body": body[:300],
                "url": url,
                "unread": Notification.objects.filter(recipient=user, is_read=False).count(),
            },
        )
    return created


def can_message(sender, recipient):
    """Messaging policy: admins ↔ anyone; teacher ↔ own students; students → teachers of their courses/admins."""
    from apps.courses.models import Course, CourseEnrollment

    if sender == recipient or not recipient.is_active:
        return False
    if sender.is_platform_admin or recipient.is_platform_admin:
        return True
    active = CourseEnrollment.ACTIVE_STATUSES
    if sender.is_teacher and recipient.is_student:
        return Course.objects.filter(teacher=sender, enrollments__student=recipient, enrollments__status__in=active).exists()
    if sender.is_student and recipient.is_teacher:
        return Course.objects.filter(teacher=recipient, enrollments__student=sender, enrollments__status__in=active).exists()
    if sender.is_teacher and recipient.is_teacher:
        return True
    # SCHOOL: a school teacher and the students of classes they teach
    from apps.school.models import ClassSubject, SchoolClass

    def _teaches(teacher_user, student):
        st = teacher_user.school_teacher
        cls_id = getattr(getattr(student, "school_profile", None), "school_class_id", None)
        if not st or not cls_id:
            return False
        return ClassSubject.objects.filter(teacher=st, school_class_id=cls_id).exists() or SchoolClass.objects.filter(pk=cls_id, homeroom_teacher=st).exists()

    if recipient.is_student and sender.school_teacher:
        return _teaches(sender, recipient)
    if sender.is_student and recipient.school_teacher:
        return _teaches(recipient, sender)
    return False
