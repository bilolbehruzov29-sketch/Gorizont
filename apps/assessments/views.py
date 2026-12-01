import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.core.permissions import teacher_or_admin_required
from apps.courses.models import Course, CourseEnrollment
from apps.notifications.models import Notification
from apps.notifications.services import notify

from . import services
from .forms import AssignmentForm, ExamForm, GradeSubmissionForm, ManualGradeForm, QuestionForm, SubmissionForm, managed_courses
from .models import Answer, Assignment, AssignmentSubmission, Exam, ExamAttempt, Grade, Question


def _err(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else _("Недостаточно прав.")


def _student_course_ids(user):
    return list(user.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES).values_list("course_id", flat=True))


# ---------------- Assignments ----------------
@login_required
def assignment_list(request):
    user = request.user
    course_id = request.GET.get("course")
    if user.is_student:
        qs = Assignment.objects.filter(course_id__in=_student_course_ids(user), is_published=True).select_related("course").prefetch_related("groups")
        subs = {s.assignment_id: s for s in user.submissions.all()}
        rows = [(a, subs.get(a.pk)) for a in qs if a.is_assigned_to(user)]
        return render(request, "assessments/assignments_student.html", {"rows": rows, "now": timezone.now()})
    qs = Assignment.objects.filter(course__in=managed_courses(user)).select_related("course").annotate(
        n_sub=Count("submissions", distinct=True),
        n_pending=Count("submissions", filter=Q(submissions__status="submitted"), distinct=True)).order_by("-due_date")
    if course_id:
        qs = qs.filter(course_id=course_id)
    return render(request, "assessments/assignments_teacher.html", {"assignments": qs, "courses": managed_courses(user), "course_id": course_id})


@teacher_or_admin_required
def assignment_form(request, pk=None):
    assignment = get_object_or_404(Assignment, pk=pk) if pk else None
    if assignment and not assignment.course.can_manage(request.user):
        raise PermissionDenied
    initial = {"course": request.GET.get("course")} if not assignment else None
    form = AssignmentForm(request.POST or None, request.FILES or None, instance=assignment, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        is_new = assignment is None
        a = form.save(commit=False)
        if is_new:
            a.created_by = request.user
        a.save()
        form.save_m2m()
        if is_new and a.is_published:
            notify(a.assigned_students(), Notification.Kind.ASSIGNMENT, _("Новое задание: %s") % a.title,
                   _("Срок сдачи: %s") % timezone.localtime(a.due_date).strftime("%d.%m.%Y %H:%M"), a.get_absolute_url())
        messages.success(request, _("Задание сохранено."))
        return redirect(a)
    return render(request, "assessments/assignment_form.html", {"form": form, "assignment": assignment})


@login_required
def assignment_detail(request, pk):
    a = get_object_or_404(Assignment.objects.select_related("course"), pk=pk)
    user = request.user
    if a.course.can_manage(user):
        subs = {s.student_id: s for s in a.submissions.select_related("student")}
        rows = [(st, subs.get(st.pk)) for st in a.assigned_students().order_by("last_name")]
        return render(request, "assessments/assignment_teacher.html", {"a": a, "rows": rows,
                                                                       "n_sub": len(subs), "n_graded": sum(1 for s in subs.values() if s.status == "graded")})
    if not (user.is_student and a.is_published and a.is_assigned_to(user)):
        raise PermissionDenied
    sub = AssignmentSubmission.objects.filter(assignment=a, student=user).first()
    form = SubmissionForm(request.POST or None, request.FILES or None, instance=sub)
    if request.method == "POST":
        try:
            if not form.is_valid():
                raise ValidationError([e for errs in form.errors.values() for e in errs])
            services.submit_assignment(a, user, form.cleaned_data.get("text", ""), request.FILES.get("file"))
            messages.success(request, _("Работа отправлена на проверку."))
            return redirect(a)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, _err(exc))
    can_submit = (not sub or sub.status != "graded") and (a.allow_late or not a.is_overdue)
    return render(request, "assessments/assignment_student.html", {"a": a, "sub": sub, "form": form, "can_submit": can_submit})


@login_required
def assignment_attachment(request, pk):
    a = get_object_or_404(Assignment, pk=pk)
    if not (a.course.can_manage(request.user) or a.is_assigned_to(request.user)) or not a.attachment:
        raise Http404
    return FileResponse(a.attachment.open("rb"), as_attachment=True, filename=a.attachment.name.rsplit("/", 1)[-1])


@login_required
def submission_file(request, pk):
    s = get_object_or_404(AssignmentSubmission.objects.select_related("assignment__course"), pk=pk)
    if not (s.student_id == request.user.id or s.assignment.course.can_manage(request.user)) or not s.file:
        raise Http404  # never reveal other students' work
    return FileResponse(s.file.open("rb"), as_attachment=True, filename=s.file.name.rsplit("/", 1)[-1])


@login_required
def submission_grade(request, pk):
    s = get_object_or_404(AssignmentSubmission.objects.select_related("assignment__course", "student"), pk=pk)
    if not s.assignment.course.can_manage(request.user):
        raise PermissionDenied
    form = GradeSubmissionForm(request.POST or None, max_score=s.assignment.max_score,
                               initial={"score": s.score, "feedback": s.feedback})
    if request.method == "POST" and form.is_valid():
        try:
            services.grade_submission(s, request.user, form.cleaned_data["score"], form.cleaned_data["feedback"],
                                      return_for_rework=form.cleaned_data["action"] == "return")
            messages.success(request, _("Сохранено."))
            nxt = s.assignment.submissions.filter(status="submitted").exclude(pk=s.pk).first()
            return redirect("assessments:submission_grade", nxt.pk) if nxt else redirect(s.assignment)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, _err(exc))
    return render(request, "assessments/submission_grade.html", {"s": s, "form": form})


# ---------------- Exams ----------------
@login_required
def exam_list(request):
    user = request.user
    if user.is_student:
        exams = [e for e in Exam.objects.filter(course_id__in=_student_course_ids(user), is_published=True).select_related("course").prefetch_related("groups") if e.is_assigned_to(user)]
        attempts = {}
        for att in user.exam_attempts.all():
            attempts.setdefault(att.exam_id, []).append(att)
        rows = [(e, attempts.get(e.pk, [])) for e in exams]
        return render(request, "assessments/exams_student.html", {"rows": rows})
    qs = Exam.objects.filter(course__in=managed_courses(user)).select_related("course").annotate(
        n_q=Count("questions", distinct=True), n_att=Count("attempts", distinct=True),
        n_review=Count("attempts", filter=Q(attempts__status="submitted"), distinct=True))
    if request.GET.get("course"):
        qs = qs.filter(course_id=request.GET["course"])
    return render(request, "assessments/exams_teacher.html", {"exams": qs})


@teacher_or_admin_required
def exam_form(request, pk=None):
    exam = get_object_or_404(Exam, pk=pk) if pk else None
    if exam and not exam.course.can_manage(request.user):
        raise PermissionDenied
    initial = {"course": request.GET.get("course")} if not exam else None
    form = ExamForm(request.POST or None, instance=exam, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        e = form.save(commit=False)
        if not exam:
            e.created_by = request.user
        e.save()
        form.save_m2m()
        messages.success(request, _("Тест сохранён. Добавьте вопросы."))
        return redirect("assessments:exam_questions", e.pk)
    return render(request, "assessments/exam_form.html", {"form": form, "exam": exam})


@teacher_or_admin_required
def exam_questions(request, pk):
    exam = get_object_or_404(Exam, pk=pk)
    if not exam.course.can_manage(request.user):
        raise PermissionDenied
    form = QuestionForm(request.POST or None, initial={"order": exam.questions.count() + 1})
    if request.method == "POST":
        if request.POST.get("delete"):
            exam.questions.filter(pk=request.POST["delete"]).delete()
            return redirect("assessments:exam_questions", exam.pk)
        if request.POST.get("publish") is not None:
            if not exam.questions.exists():
                messages.error(request, _("Добавьте хотя бы один вопрос."))
            else:
                exam.is_published = request.POST["publish"] == "1"
                exam.save(update_fields=["is_published"])
                if exam.is_published:
                    from apps.accounts.models import User as U

                    students = U.objects.filter(enrollments__course=exam.course, enrollments__status="approved")
                    gids = list(exam.groups.values_list("id", flat=True))
                    if gids:
                        students = students.filter(enrollments__group_id__in=gids)
                    notify(students.distinct(), Notification.Kind.ASSIGNMENT, _("Новый тест: %s") % exam.title, url=exam.get_absolute_url())
            return redirect("assessments:exam_questions", exam.pk)
        if form.is_valid():
            texts = [t.strip() for t in request.POST.getlist("option_text")]
            correct = set(request.POST.getlist("option_correct"))
            options = [(t, str(i) in correct) for i, t in enumerate(texts) if t]
            kind = form.cleaned_data["kind"]
            if kind != Question.Kind.TEXT:
                n_correct = sum(1 for _t, c in options if c)
                if len(options) < 2:
                    form.add_error(None, _("Нужно минимум два варианта ответа."))
                elif n_correct == 0:
                    form.add_error(None, _("Отметьте правильный вариант."))
                elif kind == Question.Kind.SINGLE and n_correct > 1:
                    form.add_error(None, _("Для вопроса с одним ответом отметьте ровно один вариант."))
            if not form.errors:
                q = form.save(commit=False)
                q.exam = exam
                q.save()
                if kind != Question.Kind.TEXT:
                    Answer.objects.bulk_create([Answer(question=q, text=t[:500], is_correct=c, order=i) for i, (t, c) in enumerate(options)])
                messages.success(request, _("Вопрос добавлен."))
                return redirect("assessments:exam_questions", exam.pk)
    return render(request, "assessments/exam_questions.html", {"exam": exam, "form": form, "questions": exam.questions.prefetch_related("answers")})


@login_required
def exam_detail(request, pk):
    exam = get_object_or_404(Exam.objects.select_related("course"), pk=pk)
    user = request.user
    if exam.course.can_manage(user):
        attempts = exam.attempts.select_related("student")
        return render(request, "assessments/exam_teacher.html", {"exam": exam, "attempts": attempts})
    if not (user.is_student and exam.is_published and exam.is_assigned_to(user)):
        raise PermissionDenied
    attempts = exam.attempts.filter(student=user)
    for a in attempts.filter(status="in_progress"):
        if a.is_expired:
            services.finish_attempt(a, auto=True)
    return render(request, "assessments/exam_student.html", {
        "exam": exam, "attempts": exam.attempts.filter(student=user), "left": max(exam.max_attempts - attempts.count(), 0),
        "active": attempts.filter(status="in_progress").first(), "now": timezone.now()})


@login_required
@require_POST
def exam_start(request, pk):
    exam = get_object_or_404(Exam, pk=pk)
    try:
        attempt = services.start_attempt(exam, request.user)
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, _err(exc))
        return redirect(exam)
    return redirect("assessments:attempt_take", attempt.pk)


def _own_attempt(request, pk):
    attempt = get_object_or_404(ExamAttempt.objects.select_related("exam", "exam__course"), pk=pk)
    if attempt.student_id != request.user.id:
        raise PermissionDenied
    return attempt


@login_required
def attempt_take(request, pk):
    attempt = _own_attempt(request, pk)
    if attempt.status != ExamAttempt.Status.IN_PROGRESS:
        return redirect("assessments:attempt_result", attempt.pk)
    if attempt.is_expired:
        services.finish_attempt(attempt, auto=True)
        messages.warning(request, _("Время вышло — тест отправлен автоматически."))
        return redirect("assessments:attempt_result", attempt.pk)
    saved = {a.question_id: a for a in attempt.answers.prefetch_related("selected")}
    questions = []
    for q in attempt.exam.questions.prefetch_related("answers"):
        a = saved.get(q.pk)
        questions.append({"q": q, "selected": set(a.selected.values_list("pk", flat=True)) if a else set(), "text": a.text_answer if a else ""})
    return render(request, "assessments/attempt_take.html", {
        "attempt": attempt, "questions": questions,
        "deadline_ts": int(attempt.deadline.timestamp() * 1000) if attempt.deadline else None})


@login_required
@require_POST
def attempt_save(request, pk):
    attempt = _own_attempt(request, pk)
    try:
        data = json.loads(request.body or "{}")
        q = get_object_or_404(Question, pk=data.get("question"), exam=attempt.exam)
        services.save_answer(attempt, q, data.get("options") or [], data.get("text"))
    except ValidationError as exc:
        return JsonResponse({"error": _err(exc), "finished": attempt.status != "in_progress"}, status=409)
    except (ValueError, TypeError):
        return JsonResponse({"error": "bad request"}, status=400)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def attempt_submit(request, pk):
    attempt = _own_attempt(request, pk)
    # Persist any answers posted with the form (fallback when JS autosave failed)
    if attempt.status == ExamAttempt.Status.IN_PROGRESS and not attempt.is_expired:
        for q in attempt.exam.questions.all():
            key = f"q{q.pk}"
            if q.kind == Question.Kind.TEXT and key in request.POST:
                services.save_answer(attempt, q, text=request.POST.get(key))
            elif key in request.POST:
                services.save_answer(attempt, q, option_ids=request.POST.getlist(key))
    services.finish_attempt(attempt, auto=attempt.is_expired)
    return redirect("assessments:attempt_result", attempt.pk)


@login_required
def attempt_result(request, pk):
    attempt = get_object_or_404(ExamAttempt.objects.select_related("exam", "exam__course", "student"), pk=pk)
    if attempt.student_id != request.user.id and not attempt.exam.course.can_manage(request.user):
        raise PermissionDenied
    if attempt.status == ExamAttempt.Status.IN_PROGRESS:
        return redirect("assessments:attempt_take", attempt.pk) if attempt.student_id == request.user.id else redirect(attempt.exam)
    answers = attempt.answers.select_related("question").prefetch_related("selected", "question__answers")
    reveal = attempt.exam.show_correct_answers or attempt.exam.course.can_manage(request.user)
    return render(request, "assessments/attempt_result.html", {"attempt": attempt, "answers": answers, "reveal": reveal})


@login_required
def attempt_review(request, pk):
    attempt = get_object_or_404(ExamAttempt.objects.select_related("exam", "exam__course", "student"), pk=pk)
    if not attempt.exam.course.can_manage(request.user):
        raise PermissionDenied
    answers = attempt.answers.select_related("question").prefetch_related("selected", "question__answers")
    if request.method == "POST":
        points, comments = {}, {}
        for a in answers:
            raw = request.POST.get(f"points_{a.pk}")
            if raw not in (None, ""):
                try:
                    points[a.pk] = Decimal(raw)
                except InvalidOperation:
                    pass
            if f"comment_{a.pk}" in request.POST:
                comments[a.pk] = request.POST[f"comment_{a.pk}"]
        try:
            services.review_attempt(attempt, request.user, points, comments)
            messages.success(request, _("Попытка оценена."))
            return redirect(attempt.exam)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, _err(exc))
    return render(request, "assessments/attempt_review.html", {"attempt": attempt, "answers": answers})


# ---------------- Grades ----------------
@login_required
def grades(request):
    user = request.user
    if user.is_student:
        by_course = {}
        for g in Grade.objects.filter(student=user).select_related("course"):
            by_course.setdefault(g.course, []).append(g)
        summary = []
        for course, items in by_course.items():
            s = sum(float(g.score) for g in items)
            m = sum(float(g.max_score) for g in items)
            summary.append((course, items, round(s * 100 / m) if m else 0))
        return render(request, "assessments/grades_student.html", {"summary": summary})
    return render(request, "assessments/grades_teacher.html", {"courses": managed_courses(user)})


@login_required
def gradebook(request, slug):
    course = get_object_or_404(Course, slug=slug)
    if not course.can_manage(request.user):
        raise PermissionDenied
    form = ManualGradeForm(request.POST or None, course=course)
    if request.method == "POST" and form.is_valid():
        g = form.save(commit=False)
        g.course, g.source, g.graded_by = course, Grade.Source.MANUAL, request.user
        g.save()
        notify(g.student, Notification.Kind.GRADE, _("Новая оценка: %s") % g.title, f"{g.score}/{g.max_score}", "/assessments/grades/")
        messages.success(request, _("Оценка выставлена."))
        return redirect("assessments:gradebook", course.slug)
    students = list(User.objects.filter(enrollments__course=course, enrollments__status__in=("approved", "completed")).distinct().order_by("last_name"))
    grades_qs = Grade.objects.filter(course=course).order_by("created_at")
    columns = list(dict.fromkeys(g.title for g in grades_qs))
    matrix = {}
    for g in grades_qs:
        matrix.setdefault(g.student_id, {})[g.title] = g
    rows = []
    for st in students:
        cells = [matrix.get(st.pk, {}).get(c) for c in columns]
        got = [c for c in cells if c]
        s, m = sum(float(c.score) for c in got), sum(float(c.max_score) for c in got)
        rows.append((st, cells, round(s * 100 / m) if m else None))
    return render(request, "assessments/gradebook.html", {"course": course, "columns": columns, "rows": rows, "form": form})
