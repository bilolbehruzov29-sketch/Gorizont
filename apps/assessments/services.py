import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.notifications.models import Notification
from apps.notifications.services import notify

from .models import AssignmentSubmission, AttemptAnswer, ExamAttempt, Grade, Question


def normalize(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower()).rstrip(".")


# ---------------- Assignments ----------------
def submit_assignment(assignment, student, text, file=None):
    if not assignment.is_published or not assignment.is_assigned_to(student):
        raise PermissionDenied
    now = timezone.now()
    late = now > assignment.due_date
    if late and not assignment.allow_late:
        raise ValidationError(_("Срок сдачи истёк."))
    sub = AssignmentSubmission.objects.filter(assignment=assignment, student=student).first()
    if sub and sub.status == AssignmentSubmission.Status.GRADED:
        raise ValidationError(_("Работа уже проверена. Повторная сдача невозможна."))
    if not text.strip() and not file and not (sub and sub.file):
        raise ValidationError(_("Добавьте текст ответа или файл."))
    sub = sub or AssignmentSubmission(assignment=assignment, student=student)
    sub.text = text
    if file:
        sub.file = file
    sub.status = AssignmentSubmission.Status.SUBMITTED
    sub.is_late = late
    sub.submitted_at = now
    sub.full_clean(exclude=["assignment", "student"])
    sub.save()
    from apps.gamification.services import evaluate_achievements

    evaluate_achievements(student)
    return sub


@transaction.atomic
def grade_submission(submission, grader, score, feedback, return_for_rework=False):
    assignment = submission.assignment
    if not assignment.course.can_manage(grader):
        raise PermissionDenied
    if score is not None and not (0 <= score <= assignment.max_score):
        raise ValidationError(_("Балл должен быть от 0 до %d.") % assignment.max_score)
    submission.feedback = feedback
    submission.graded_by = grader
    submission.graded_at = timezone.now()
    if return_for_rework:
        submission.status = AssignmentSubmission.Status.RETURNED
        submission.score = None
        submission.save()
        Grade.objects.filter(submission=submission).delete()
        notify(submission.student, Notification.Kind.GRADE, _("Работа возвращена на доработку: %s") % assignment.title,
               feedback[:200], assignment.get_absolute_url())
        return submission
    submission.status = AssignmentSubmission.Status.GRADED
    submission.score = score
    submission.save()
    Grade.objects.update_or_create(
        submission=submission,
        defaults={"student": submission.student, "course": assignment.course, "title": assignment.title,
                  "source": Grade.Source.ASSIGNMENT, "score": score, "max_score": assignment.max_score,
                  "comment": feedback, "graded_by": grader},
    )
    notify(submission.student, Notification.Kind.GRADE, _("Новая оценка: %s") % assignment.title,
           f"{score}/{assignment.max_score}", assignment.get_absolute_url())
    return submission


# ---------------- Exams ----------------
def start_attempt(exam, student):
    if not exam.is_open() or not exam.is_assigned_to(student):
        raise PermissionDenied
    active = exam.attempts.filter(student=student, status=ExamAttempt.Status.IN_PROGRESS).first()
    if active:
        if active.is_expired:
            finish_attempt(active, auto=True)
        else:
            return active
    used = exam.attempts.filter(student=student).count()
    if used >= exam.max_attempts:
        raise ValidationError(_("Попытки закончились."))
    if not exam.questions.exists():
        raise ValidationError(_("В тесте нет вопросов."))
    return ExamAttempt.objects.create(exam=exam, student=student, max_score=exam.max_score)


def save_answer(attempt, question, option_ids=None, text=None):
    if attempt.status != ExamAttempt.Status.IN_PROGRESS:
        raise ValidationError(_("Попытка уже завершена."))
    if attempt.is_expired:
        finish_attempt(attempt, auto=True)
        raise ValidationError(_("Время вышло. Тест отправлен автоматически."))
    if question.exam_id != attempt.exam_id:
        raise PermissionDenied
    ans, _c = AttemptAnswer.objects.get_or_create(attempt=attempt, question=question)
    if question.kind == Question.Kind.TEXT:
        ans.text_answer = (text or "")[:5000]
        ans.save(update_fields=["text_answer"])
    else:
        valid = list(question.answers.filter(pk__in=option_ids or []).values_list("pk", flat=True))
        if question.kind == Question.Kind.SINGLE:
            valid = valid[:1]
        ans.selected.set(valid)
    return ans


def _auto_grade(answer):
    q = answer.question
    if q.kind == Question.Kind.TEXT:
        if q.reference_answer and normalize(answer.text_answer) == normalize(q.reference_answer):
            return True, Decimal(q.points)
        if q.reference_answer and not answer.text_answer.strip():
            return False, Decimal(0)
        return None, None  # requires teacher review
    correct = set(q.answers.filter(is_correct=True).values_list("pk", flat=True))
    chosen = set(answer.selected.values_list("pk", flat=True))
    ok = bool(correct) and chosen == correct
    return ok, Decimal(q.points if ok else 0)


@transaction.atomic
def finish_attempt(attempt, auto=False):
    attempt = ExamAttempt.objects.select_for_update().get(pk=attempt.pk)
    if attempt.status != ExamAttempt.Status.IN_PROGRESS:
        return attempt
    for q in attempt.exam.questions.all():
        AttemptAnswer.objects.get_or_create(attempt=attempt, question=q)
    pending = False
    for ans in attempt.answers.select_related("question"):
        ok, pts = _auto_grade(ans)
        ans.is_correct, ans.points_awarded = ok, pts
        ans.save(update_fields=["is_correct", "points_awarded"])
        pending |= ok is None
    attempt.finished_at = timezone.now()
    attempt.auto_submitted = auto
    attempt.max_score = attempt.exam.max_score
    attempt.score = sum((a.points_awarded or 0) for a in attempt.answers.all())
    attempt.status = ExamAttempt.Status.SUBMITTED if pending else ExamAttempt.Status.GRADED
    attempt.save()
    if pending:
        notify(attempt.exam.course.teacher, Notification.Kind.GRADE, _("Тест ждёт проверки: %s") % attempt.exam.title,
               attempt.student.display_name, f"/assessments/attempts/{attempt.pk}/review/")
    else:
        _record_exam_grade(attempt, None)
    return attempt


def _record_exam_grade(attempt, grader):
    Grade.objects.update_or_create(
        attempt=attempt,
        defaults={"student": attempt.student, "course": attempt.exam.course, "title": attempt.exam.title,
                  "source": Grade.Source.EXAM, "score": attempt.score, "max_score": attempt.max_score, "graded_by": grader},
    )
    notify(attempt.student, Notification.Kind.GRADE, _("Результат теста: %s") % attempt.exam.title,
           f"{attempt.percent}%", f"/assessments/attempts/{attempt.pk}/")
    from apps.gamification.services import evaluate_achievements

    evaluate_achievements(attempt.student)


@transaction.atomic
def review_attempt(attempt, grader, points_by_answer, comments=None):
    if not attempt.exam.course.can_manage(grader):
        raise PermissionDenied
    comments = comments or {}
    for ans in attempt.answers.select_related("question"):
        if ans.pk in points_by_answer:
            pts = max(0, min(Decimal(points_by_answer[ans.pk]), Decimal(ans.question.points)))
            ans.points_awarded = pts
            ans.is_correct = pts >= ans.question.points
        if ans.pk in comments:
            ans.teacher_comment = comments[ans.pk][:500]
        ans.save()
    if attempt.answers.filter(points_awarded__isnull=True).exists():
        raise ValidationError(_("Оцените все ответы."))
    attempt.score = sum(a.points_awarded for a in attempt.answers.all())
    attempt.status = ExamAttempt.Status.GRADED
    attempt.save(update_fields=["score", "status"])
    _record_exam_grade(attempt, grader)
    return attempt
