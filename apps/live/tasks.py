from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.notifications.models import Notification
from apps.notifications.services import notify

from .models import LiveClass


@shared_task
def send_upcoming_class_reminders(window_minutes=60):
    now = timezone.now()
    count = 0
    for lc in LiveClass.objects.filter(status="scheduled", reminder_sent=False,
                                       scheduled_start__range=(now, now + timedelta(minutes=window_minutes))).select_related("course"):
        when = timezone.localtime(lc.scheduled_start).strftime("%H:%M")
        recipients = list(lc.invited_students()) + [lc.teacher]
        notify(recipients, Notification.Kind.CLASS_UPCOMING, f"⏰ Скоро урок: {lc.title}", f"{lc.course.title}, начало в {when}", lc.get_absolute_url())
        lc.reminder_sent = True
        lc.save(update_fields=["reminder_sent"])
        count += 1
    return count
