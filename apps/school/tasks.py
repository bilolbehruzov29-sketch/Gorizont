from celery import shared_task
from django.utils import timezone

from apps.notifications.models import Notification
from apps.notifications.services import notify

from . import services as S
from .models import SchoolStudentProfile


@shared_task
def notify_today_lessons():
    """Morning digest: today's school lessons and homework due today (SCHOOL environment)."""
    today = timezone.localdate()
    sent = 0
    for profile in SchoolStudentProfile.objects.filter(school_class__isnull=False).select_related("user", "school_class"):
        user = profile.user
        if not user.is_active:
            continue
        lessons = S.lessons_for_day(user, today, profile)
        due = S.student_homework(user, profile).filter(due_date=today).count()
        if not lessons and not due:
            continue
        first = lessons[0][0].start_time.strftime("%H:%M") if lessons else ""
        body = f"Уроков: {len(lessons)}" + (f", первый в {first}" if first else "") + (f". Сдать сегодня: {due}" if due else "")
        notify(user, Notification.Kind.CLASS_UPCOMING, "Школа: расписание на сегодня", body, "/school/overview/")
        sent += 1
    return sent
