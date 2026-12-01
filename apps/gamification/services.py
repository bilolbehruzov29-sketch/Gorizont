from django.db.models import Sum

from apps.notifications.models import Notification
from apps.notifications.services import notify

from .models import Achievement, Certificate, UserAchievement


def _metric(user, criterion):
    from apps.ai_tutor.models import AIMessage, VideoWatchHistory
    from apps.assessments.models import AssignmentSubmission, ExamAttempt
    from apps.courses.models import CourseEnrollment, LearningProgress
    from apps.live.models import LiveClassParticipant

    C = Achievement.Criterion
    if criterion == C.LESSONS_COMPLETED:
        return LearningProgress.objects.filter(student=user, completed=True).count()
    if criterion == C.COURSES_COMPLETED:
        return CourseEnrollment.objects.filter(student=user, status="completed").count()
    if criterion == C.ASSIGNMENTS_SUBMITTED:
        return AssignmentSubmission.objects.filter(student=user).count()
    if criterion in (C.EXAMS_PASSED, C.PERFECT_EXAMS):
        attempts = ExamAttempt.objects.filter(student=user, status="graded").select_related("exam")
        if criterion == C.PERFECT_EXAMS:
            return len({a.exam_id for a in attempts if a.max_score and a.score >= a.max_score})
        return len({a.exam_id for a in attempts if a.passed})
    if criterion == C.AI_QUESTIONS:
        return AIMessage.objects.filter(conversation__user=user, role="user").count()
    if criterion == C.VIDEOS_WATCHED:
        return VideoWatchHistory.objects.filter(user=user).count()
    if criterion == C.LIVE_CLASSES:
        return LiveClassParticipant.objects.filter(user=user, is_removed=False).count()
    if criterion == C.STREAK_DAYS:
        profile = getattr(user, "student_profile", None)
        return profile.streak_days if profile else 0
    return 0


def evaluate_achievements(user, criteria=None):
    """Award any achievements whose threshold the user has reached. Returns new awards."""
    if not user.is_student:
        return []
    owned = set(UserAchievement.objects.filter(user=user).values_list("achievement_id", flat=True))
    qs = Achievement.objects.exclude(id__in=owned)
    if criteria:
        qs = qs.filter(criterion__in=criteria)
    cache, awarded = {}, []
    for ach in qs:
        if ach.criterion not in cache:
            cache[ach.criterion] = _metric(user, ach.criterion)
        if cache[ach.criterion] >= ach.threshold:
            UserAchievement.objects.get_or_create(user=user, achievement=ach)
            profile = user.student_profile
            profile.xp += ach.xp_reward
            profile.save(update_fields=["xp"])
            notify(user, Notification.Kind.ACHIEVEMENT, f"🏆 {ach.name}", ach.description, "/achievements/")
            awarded.append(ach)
    return awarded


def course_final_percent(student, course):
    from apps.assessments.models import Grade

    agg = Grade.objects.filter(student=student, course=course).aggregate(s=Sum("score"), m=Sum("max_score"))
    return round(float(agg["s"]) * 100 / float(agg["m"])) if agg["m"] else 0


def issue_certificate(enrollment, issued_by=None):
    cert, created = Certificate.objects.get_or_create(
        student=enrollment.student,
        course=enrollment.course,
        defaults={"final_percent": course_final_percent(enrollment.student, enrollment.course), "issued_by": issued_by},
    )
    if created:
        notify(
            enrollment.student, Notification.Kind.ACHIEVEMENT,
            f"🎓 Сертификат: {enrollment.course.title}", "Поздравляем с завершением курса!", cert.get_absolute_url(),
        )
    return cert
