"""Builds calendar events (live classes, recurring slots, deadlines, exams) visible to a user."""
from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.assessments.models import Assignment, Exam
from apps.courses.models import Course, CourseEnrollment
from apps.live.models import LiveClass

COLORS = {"live": "#5b5bf7", "slot": "#8b5cf6", "assignment": "#d97706", "exam": "#e11d48"}


def user_courses(user):
    if user.is_platform_admin:
        return Course.objects.all()
    if user.is_teacher:
        return Course.objects.filter(Q(teacher=user) | Q(assistants=user)).distinct()
    return Course.objects.filter(enrollments__student=user, enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES)


def build_events(user, start, end, course_id=None, teacher_id=None):
    courses = user_courses(user)
    if course_id:
        courses = courses.filter(pk=course_id)
    if teacher_id and user.is_platform_admin:
        courses = courses.filter(teacher_id=teacher_id)
    course_ids = list(courses.values_list("id", flat=True))
    student_groups = {}
    if user.is_student:
        student_groups = dict(user.enrollments.filter(course_id__in=course_ids).values_list("course_id", "group_id"))
    events = []

    for lc in LiveClass.objects.filter(course_id__in=course_ids, scheduled_start__range=(start, end)).exclude(status="cancelled").select_related("course"):
        if user.is_student and lc.group_id and student_groups.get(lc.course_id) != lc.group_id:
            continue
        events.append({"id": f"live-{lc.pk}", "title": f"🎥 {lc.title}", "start": lc.scheduled_start.isoformat(), "end": lc.scheduled_end.isoformat(),
                       "url": lc.get_absolute_url(), "color": COLORS["live"], "extendedProps": {"kind": "live", "course": lc.course.title, "status": lc.status}})

    from apps.schedule.models import CourseScheduleSlot

    tz = timezone.get_current_timezone()
    for slot in CourseScheduleSlot.objects.filter(course_id__in=course_ids).select_related("course", "group"):
        if user.is_student and slot.group_id and student_groups.get(slot.course_id) != slot.group_id:
            continue
        c = slot.course
        day = timezone.localtime(start).date()
        last = timezone.localtime(end).date()
        while day <= last:
            if day.weekday() == slot.weekday and (not c.start_date or day >= c.start_date) and (not c.end_date or day <= c.end_date):
                s = timezone.make_aware(datetime.combine(day, slot.start_time), tz)
                e = timezone.make_aware(datetime.combine(day, slot.end_time), tz)
                events.append({"id": f"slot-{slot.pk}-{day}", "title": f"{c.title}{' · ' + slot.group.name if slot.group else ''}", "start": s.isoformat(),
                               "end": e.isoformat(), "url": c.get_absolute_url(), "color": COLORS["slot"], "extendedProps": {"kind": "slot", "location": slot.location}})
            day += timedelta(days=1)

    for a in Assignment.objects.filter(course_id__in=course_ids, is_published=True, due_date__range=(start, end)).select_related("course").prefetch_related("groups"):
        if user.is_student and not a.is_assigned_to(user):
            continue
        events.append({"id": f"asg-{a.pk}", "title": f"📝 {a.title}", "start": a.due_date.isoformat(), "url": a.get_absolute_url(),
                       "color": COLORS["assignment"], "extendedProps": {"kind": "assignment", "course": a.course.title}})

    exams = Exam.objects.filter(course_id__in=course_ids).filter(Q(available_from__range=(start, end)) | Q(available_until__range=(start, end))).select_related("course")
    for x in exams:
        if user.is_student and (not x.is_published or not x.is_assigned_to(user)):
            continue
        events.append({"id": f"exam-{x.pk}", "title": f"🧪 {x.title}", "start": x.available_from.isoformat(),
                       "end": (x.available_until or x.available_from + timedelta(hours=1)).isoformat(), "url": x.get_absolute_url(),
                       "color": COLORS["exam"], "extendedProps": {"kind": "exam", "course": x.course.title}})
    return events
