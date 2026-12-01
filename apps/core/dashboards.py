"""Data builders for the role-specific dashboards."""
from datetime import timedelta

from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from apps.accounts.models import AuditLog, User
from apps.assessments.models import Assignment, AssignmentSubmission, Exam, Grade
from apps.courses.models import Course, CourseEnrollment
from apps.live.models import LiveClass


def _month_series(qs, field, months=12):
    now = timezone.now()
    start = (now.replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = {r["m"].strftime("%Y-%m"): r["n"] for r in qs.filter(**{f"{field}__gte": start})
            .annotate(m=TruncMonth(field)).values("m").annotate(n=Count("id"))}
    labels, values, cursor = [], [], start
    for _ in range(months):
        key = cursor.strftime("%Y-%m")
        labels.append(cursor.strftime("%m.%Y"))
        values.append(rows.get(key, 0))
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return labels, values


def admin_dashboard():
    now = timezone.now()
    users = User.objects.all()
    labels, reg_values = _month_series(users, "date_joined")
    base = users.filter(date_joined__lt=now - timedelta(days=365)).count()
    cumulative, total = [], base
    for v in reg_values:
        total += v
        cumulative.append(total)
    _l, enroll_values = _month_series(CourseEnrollment.objects.all(), "requested_at")
    since = now - timedelta(days=13)
    activity = {r["d"]: r["n"] for r in AuditLog.objects.filter(created_at__gte=since.replace(hour=0, minute=0))
                .annotate(d=TruncDate("created_at")).values("d").annotate(n=Count("id"))}
    days = [(since + timedelta(days=i)).date() for i in range(14)]
    active_users = User.objects.filter(last_activity__gte=now - timedelta(days=7)).count()
    return {
        "stats": {
            "students": users.filter(role="student").count(),
            "teachers": users.filter(role="teacher").count(),
            "courses": Course.objects.count(),
            "live_now": LiveClass.objects.filter(status="live").count(),
            "new_users_30": users.filter(date_joined__gte=now - timedelta(days=30)).count(),
            "active_7": active_users,
            "enrollments": CourseEnrollment.objects.filter(status__in=CourseEnrollment.ACTIVE_STATUSES).count(),
            "pending": CourseEnrollment.objects.filter(status="pending").count(),
        },
        "chart": {
            "labels": labels, "users_cumulative": cumulative, "registrations": reg_values, "enrollments": enroll_values,
            "activity_labels": [d.strftime("%d.%m") for d in days], "activity": [activity.get(d, 0) for d in days],
        },
        "recent_logs": AuditLog.objects.select_related("actor")[:10],
        "new_users": users.order_by("-date_joined")[:6],
        "top_courses": Course.objects.annotate(n=Count("enrollments", filter=Q(enrollments__status__in=("approved", "completed")))).order_by("-n")[:5],
        "upcoming_classes": LiveClass.objects.filter(scheduled_start__gte=now - timedelta(hours=2), status__in=("scheduled", "live")).select_related("course", "teacher")[:6],
    }


def teacher_dashboard(user):
    now = timezone.now()
    courses = Course.objects.filter(Q(teacher=user) | Q(assistants=user)).distinct().annotate(
        n_students=Count("enrollments", filter=Q(enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES), distinct=True))
    course_ids = list(courses.values_list("id", flat=True))
    students = User.objects.filter(enrollments__course_id__in=course_ids, enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES).distinct()
    perf, analytics = [], []
    for c in courses:
        agg = Grade.objects.filter(course=c).aggregate(s=Sum("score"), m=Sum("max_score"))
        avg_grade = round(float(agg["s"]) * 100 / float(agg["m"])) if agg["m"] else 0
        perf.append((c.title[:28], avg_grade))
        active = list(c.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES))
        progress = [e.progress_percent() for e in active]
        analytics.append({"course": c, "students": len(active), "avg_progress": round(sum(progress) / len(progress)) if progress else 0,
                          "avg_grade": avg_grade if agg["m"] else None, "completed": sum(1 for e in active if e.status == "completed"),
                          "at_risk": sum(1 for p in progress if p < 20)})
    return {
        "courses": courses,
        "stats": {
            "courses": len(course_ids),
            "students": students.count(),
            "to_review": AssignmentSubmission.objects.filter(assignment__course_id__in=course_ids, status="submitted").count(),
            "classes_week": LiveClass.objects.filter(course_id__in=course_ids, scheduled_start__range=(now, now + timedelta(days=7))).count(),
        },
        "upcoming_classes": LiveClass.objects.filter(course_id__in=course_ids, status__in=("scheduled", "live"),
                                                     scheduled_start__gte=now - timedelta(hours=2)).select_related("course")[:6],
        "submissions": AssignmentSubmission.objects.filter(assignment__course_id__in=course_ids, status="submitted")
        .select_related("student", "assignment", "assignment__course")[:8],
        "pending_enrollments": CourseEnrollment.objects.filter(course_id__in=course_ids, status="pending").select_related("student", "course")[:6],
        "perf_chart": {"labels": [p[0] for p in perf], "values": [p[1] for p in perf]},
        "analytics": analytics,
    }


def student_dashboard(user):
    from apps.courses.models import LearningProgress

    now = timezone.now()
    today = timezone.localdate()
    enrollments = list(user.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES).select_related("course", "course__teacher", "course__category"))
    course_ids = [e.course_id for e in enrollments]
    submitted_ids = set(user.submissions.values_list("assignment_id", flat=True))
    due = [a for a in Assignment.objects.filter(course_id__in=course_ids, is_published=True, due_date__gte=now - timedelta(days=3))
           .select_related("course").prefetch_related("groups").order_by("due_date") if a.pk not in submitted_ids and a.is_assigned_to(user)][:5]
    exams = [e for e in Exam.objects.filter(course_id__in=course_ids, is_published=True).filter(Q(available_until__isnull=True) | Q(available_until__gte=now))
             .select_related("course")[:10] if e.is_assigned_to(user)][:5]
    classes = [lc for lc in LiveClass.objects.filter(course_id__in=course_ids, status__in=("scheduled", "live"),
                                                     scheduled_start__gte=now - timedelta(hours=2)).select_related("course", "teacher")[:12] if lc.can_join(user)][:4]
    done = set(LearningProgress.objects.filter(student=user, completed=True).values_list("lesson_id", flat=True))
    last_open = dict(LearningProgress.objects.filter(student=user).values_list("lesson__course_id").annotate(m=Max("last_opened_at")))
    continue_items = []
    for e in enrollments:
        lessons = list(e.course.lessons.filter(is_published=True))
        nxt = next((ls for ls in lessons if ls.pk not in done), lessons[0] if lessons else None)
        continue_items.append({"course": e.course, "progress": e.progress_percent(), "url": nxt.get_absolute_url() if nxt else e.course.get_absolute_url(),
                               "recent": last_open.get(e.course_id) or e.requested_at, "status": e.status})
    continue_items.sort(key=lambda x: (x["status"] == "completed", -x["recent"].timestamp()))
    days = [today - timedelta(days=6 - i) for i in range(7)]
    per_day = {r["d"]: r["n"] for r in LearningProgress.objects.filter(student=user, completed=True, completed_at__date__gte=days[0])
               .annotate(d=TruncDate("completed_at")).values("d").annotate(n=Count("id"))}
    activity = [per_day.get(d, 0) for d in days]
    avg = Grade.objects.filter(student=user).aggregate(s=Sum("score"), m=Sum("max_score"))
    progress_values = [c["progress"] for c in continue_items]
    return {
        "continue_items": continue_items[:3],
        "due": due, "exams": exams, "classes": classes,
        "grades": Grade.objects.filter(student=user).select_related("course")[:5],
        "recommendation": user.ai_recommendations.first(),
        "activity": {"labels": [d.strftime("%d.%m") for d in days], "values": activity, "total": sum(activity)},
        "stats": {
            "courses": len(enrollments),
            "new_courses": sum(1 for e in enrollments if e.requested_at >= now - timedelta(days=30)),
            "lessons_done": len(done),
            "lessons_week": sum(activity),
            "completed": sum(1 for e in enrollments if e.status == "completed"),
            "avg_progress": round(sum(progress_values) / len(progress_values)) if progress_values else 0,
            "avg_grade": round(float(avg["s"]) * 100 / float(avg["m"])) if avg["m"] else None,
            "xp": user.student_profile.xp, "streak": user.student_profile.streak_days,
        },
        "achievements": user.achievements.select_related("achievement")[:3],
        "today": today,
    }


def learning_hub_summary(user):
    from django.utils.translation import gettext as _

    from apps.live.models import LiveClass

    now = timezone.now()
    if user.is_student:
        enrollments = list(user.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES).select_related("course"))
        progress = [e.progress_percent() for e in enrollments]
        live = LiveClass.objects.filter(course__in=[e.course_id for e in enrollments], status__in=("scheduled", "live"), scheduled_start__gte=now).count()
        return {"kpis": [(len(enrollments), _("курсов")), (f"{round(sum(progress) / len(progress)) if progress else 0}%", _("прогресс")), (live, _("онлайн-уроков"))],
                "next": enrollments[0].course if enrollments else None}
    if user.is_teacher or user.is_platform_admin:
        courses = Course.objects.all() if user.is_platform_admin else Course.objects.filter(teacher=user)
        return {"kpis": [(courses.count(), _("курсов")),
                         (CourseEnrollment.objects.filter(course__in=courses, status__in=CourseEnrollment.ACTIVE_STATUSES).values("student").distinct().count(), _("учеников")),
                         (AssignmentSubmission.objects.filter(assignment__course__in=courses, status="submitted").count(), _("на проверке"))], "next": None}
    return {"kpis": [(Course.objects.filter(is_published=True).count(), _("курсов")), ("AI", "Teacher"), ("YT", "Video Tutor")], "next": None}
