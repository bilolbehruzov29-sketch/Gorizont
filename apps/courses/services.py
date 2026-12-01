"""Course enrollment & progress business logic (single source of truth for views and API)."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.audit import log_action
from apps.notifications.models import Notification
from apps.notifications.services import notify

from .models import Course, CourseEnrollment, LearningProgress

S = CourseEnrollment.Status


@transaction.atomic
def request_enrollment(course, student):
    if not student.is_student:
        raise PermissionDenied(_("Записываться на курсы могут только ученики."))
    course = Course.objects.select_for_update().get(pk=course.pk)
    enrollment = CourseEnrollment.objects.filter(course=course, student=student).first()
    if enrollment and enrollment.status in (S.APPROVED, S.COMPLETED, S.PENDING):
        raise ValidationError(_("Вы уже подали заявку или записаны на этот курс."))
    if not course.accepts_enrollment:
        raise ValidationError(_("Запись на этот курс сейчас недоступна."))
    status = S.PENDING if course.requires_approval() else S.APPROVED
    if enrollment is None:
        enrollment = CourseEnrollment(course=course, student=student)
    enrollment.status = status
    enrollment.payment_status = "not_required" if course.is_free else "pending"
    enrollment.requested_at = timezone.now()
    enrollment.decided_at = timezone.now() if status == S.APPROVED else None
    enrollment.save()
    if status == S.APPROVED:
        notify(student, Notification.Kind.ENROLLMENT, _("Вы записаны на курс «%s»") % course.title, url=course.get_absolute_url())
        notify(course.teacher, Notification.Kind.ENROLLMENT, _("Новый ученик на курсе «%s»") % course.title,
               student.display_name, f"/courses/{course.slug}/manage/students/")
    else:
        from apps.accounts.models import User

        managers = [course.teacher, *User.objects.filter(role="admin", is_active=True)]
        notify(managers, Notification.Kind.ENROLLMENT, _("Заявка на курс «%s»") % course.title,
               student.display_name, "/manage/enrollments/?status=pending")
    return enrollment


def cancel_enrollment(enrollment, by_user):
    if by_user != enrollment.student and not enrollment.course.can_manage(by_user):
        raise PermissionDenied
    if enrollment.status == S.COMPLETED:
        raise ValidationError(_("Нельзя отменить завершённый курс."))
    enrollment.status = S.CANCELLED
    enrollment.decided_at = timezone.now()
    enrollment.decided_by = by_user
    enrollment.save(update_fields=["status", "decided_at", "decided_by"])
    return enrollment


def decide_enrollment(enrollment, by_user, approve, request=None, group=None):
    if not enrollment.course.can_manage(by_user):
        raise PermissionDenied
    if approve and enrollment.status != S.APPROVED and enrollment.course.seats_left <= 0 and enrollment.status != S.PENDING:
        raise ValidationError(_("На курсе нет свободных мест."))
    enrollment.status = S.APPROVED if approve else S.REJECTED
    if approve and enrollment.payment_status == "pending":
        enrollment.payment_status = "paid" if by_user.is_platform_admin else "waived"
    enrollment.decided_at = timezone.now()
    enrollment.decided_by = by_user
    if group is not None:
        enrollment.group = group
    enrollment.save()
    course = enrollment.course
    if approve:
        notify(enrollment.student, Notification.Kind.ENROLLMENT, _("Запись на курс «%s» подтверждена") % course.title,
               url=course.get_absolute_url())
    else:
        notify(enrollment.student, Notification.Kind.ENROLLMENT, _("Заявка на курс «%s» отклонена") % course.title,
               url=course.get_absolute_url())
    log_action(by_user, "enrollment.approve" if approve else "enrollment.reject",
               f"{'Approved' if approve else 'Rejected'} {enrollment.student} for {course}", enrollment, request)
    return enrollment


def admin_enroll(course, student, by_user, group=None, request=None):
    """Directly enroll a student (admin/teacher action) — bypasses approval but not capacity."""
    if not course.can_manage(by_user):
        raise PermissionDenied
    if not student.is_student:
        raise ValidationError(_("Пользователь не является учеником."))
    enrollment, _created = CourseEnrollment.objects.get_or_create(course=course, student=student)
    if enrollment.status not in CourseEnrollment.ACTIVE_STATUSES and course.seats_left <= 0:
        raise ValidationError(_("На курсе нет свободных мест."))
    enrollment.status = S.APPROVED
    enrollment.decided_at = timezone.now()
    enrollment.decided_by = by_user
    enrollment.group = group
    enrollment.save()
    notify(student, Notification.Kind.ENROLLMENT, _("Вы записаны на курс «%s»") % course.title, url=course.get_absolute_url())
    log_action(by_user, "enrollment.add", f"Enrolled {student} into {course}", enrollment, request)
    return enrollment


def record_lesson_open(lesson, student):
    if not student.is_student:
        return None
    progress, _ = LearningProgress.objects.get_or_create(student=student, lesson=lesson)
    progress.save(update_fields=["last_opened_at"])
    student.student_profile.register_study_day()
    return progress


def complete_lesson(lesson, student):
    from apps.gamification.services import evaluate_achievements

    if not lesson.course.is_enrolled(student):
        raise PermissionDenied
    progress, _ = LearningProgress.objects.get_or_create(student=student, lesson=lesson)
    progress.mark_completed()
    enrollment = CourseEnrollment.objects.get(course=lesson.course, student=student)
    evaluate_achievements(student)
    return progress, enrollment.progress_percent()


def complete_course(enrollment, by_user):
    from apps.gamification.services import evaluate_achievements, issue_certificate

    if not enrollment.course.can_manage(by_user):
        raise PermissionDenied
    if enrollment.status != S.APPROVED:
        raise ValidationError(_("Завершить можно только активную запись."))
    enrollment.status = S.COMPLETED
    enrollment.completed_at = timezone.now()
    enrollment.save(update_fields=["status", "completed_at"])
    cert = issue_certificate(enrollment, issued_by=by_user)
    evaluate_achievements(enrollment.student)
    return cert


def notify_new_material(lesson, title):
    from apps.accounts.models import User

    students = User.objects.filter(enrollments__course=lesson.course, enrollments__status="approved")
    notify(students, Notification.Kind.MATERIAL, _("Новые материалы: %s") % lesson.course.title, title, lesson.get_absolute_url())
