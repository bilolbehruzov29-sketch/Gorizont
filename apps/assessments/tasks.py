from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.notifications.models import Notification
from apps.notifications.services import notify

from .models import Assignment


@shared_task
def send_deadline_reminders():
    now = timezone.now()
    sent = 0
    for a in Assignment.objects.filter(is_published=True, reminder_sent=False, due_date__range=(now, now + timedelta(hours=24))):
        submitted = set(a.submissions.values_list("student_id", flat=True))
        students = [s for s in a.assigned_students() if s.pk not in submitted]
        notify(students, Notification.Kind.ASSIGNMENT, f"⏰ Завтра срок сдачи: {a.title}",
               timezone.localtime(a.due_date).strftime("%d.%m %H:%M"), a.get_absolute_url())
        a.reminder_sent = True
        a.save(update_fields=["reminder_sent"])
        sent += len(students)
    return sent
