import calendar
import csv
import io
from datetime import date, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit import log_action
from apps.notifications.models import Notification
from apps.notifications.services import notify

from . import services as S
from .forms import (AnnouncementForm, AttendanceForm, CheckWorkForm, ExamForm, FileImportForm, HomeworkForm, PersonalGradeForm, ProgressForm,
                    SchoolSetupForm, TeacherHomeworkForm, TimetableEntryForm)
from .integrations import edonish
from .integrations.base import AuthorizationExpired, OfficialAPIUnavailable
from .integrations.importers import DATASETS, Importer, ImportError_
from .models import (ClassSubject, HomeworkProgress, SchoolAnnouncement, SchoolAttendance, SchoolClass, SchoolExam, SchoolGrade,
                     SchoolHomework, SchoolStudentProfile, SchoolSubject, SchoolTeacher, SchoolTextbook, Source, TimetableChange,
                     TimetableEntry)


# ---------------- access helpers ----------------
def school_view(view):
    """Students (with a confirmed school), school teachers; admins are sent to school administration."""

    @wraps(view)
    @login_required
    def wrapper(request, *a, **kw):
        user = request.user
        if user.is_platform_admin:
            return redirect("school:admin_home")
        if user.school_teacher:
            request.school_role, request.school_profile = "teacher", None
            return view(request, *a, **kw)
        if not user.is_student:
            return render(request, "school/no_access.html", status=403)
        profile = S.profile_for(user)
        if not profile or not profile.is_complete:
            if view.__name__ not in ("overview",):
                messages.info(request, _("Сначала укажите свою школу и класс."))
            return redirect("school:setup")
        request.school_role, request.school_profile = "student", profile
        return view(request, *a, **kw)

    return wrapper


def student_only(request):
    if request.school_role != "student":
        raise PermissionDenied


def teacher_only(request):
    if request.school_role != "teacher":
        raise PermissionDenied


def _pair(request, value):
    try:
        class_id, subject_id = (int(x) for x in value.split(":"))
    except (ValueError, AttributeError):
        raise PermissionDenied
    pair = S.teacher_pairs(request.user).filter(school_class_id=class_id, subject_id=subject_id).first()
    if not pair:
        raise PermissionDenied
    return pair


# ---------------- setup / overview ----------------
@login_required
def setup(request):
    if not request.user.is_student:
        return redirect("school:overview")
    profile, _c = SchoolStudentProfile.objects.get_or_create(user=request.user)
    locked = profile.confirmed_by_school
    form = SchoolSetupForm(request.POST or None, initial={"school_class": profile.school_class_id})
    if request.method == "POST" and not locked and form.is_valid():
        cls = form.cleaned_data["school_class"]
        profile.school, profile.school_class, profile.confirmed_by_student = cls.school, cls, True
        profile.source = Source.MANUAL
        profile.save()
        log_action(request.user, "school.profile.confirm", f"Student confirmed {cls.school} / {cls}", profile, request)
        messages.success(request, _("Школа и класс сохранены. Администратор школы может подтвердить привязку."))
        return redirect("school:overview")
    return render(request, "school/setup.html", {"form": form, "profile": profile, "locked": locked,
                                                 "missing": S.missing_profile_fields(profile)})


@school_view
def overview(request):
    today = timezone.localdate()
    if request.school_role == "teacher":
        st = request.user.school_teacher
        pairs = S.teacher_pairs(request.user)
        lessons = TimetableEntry.objects.filter(teacher=st, weekday=today.weekday(), owner__isnull=True).select_related("subject", "school_class").order_by("lesson_number")
        return render(request, "school/teacher_overview.html", {
            "st": st, "pairs": pairs, "lessons": lessons, "today": today,
            "homework": SchoolHomework.objects.filter(teacher=st, due_date__gte=today).select_related("subject", "school_class")[:8],
            "recent_grades": SchoolGrade.objects.filter(teacher=st).select_related("student", "subject")[:8],
            "classes": S.teacher_classes(request.user)})
    user, profile = request.user, request.school_profile
    grades = list(S.student_grades(user)[:200])
    averages = S.subject_averages(grades)
    hw_qs = S.student_homework(user, profile).filter(due_date__gte=today - timedelta(days=3)).order_by("due_date")[:30]
    progress = {p.homework_id: p for p in HomeworkProgress.objects.filter(student=user, homework__in=hw_qs)}
    homework = [(h, S.homework_status(h, progress.get(h.pk), today)) for h in hw_qs]
    homework = [x for x in homework if x[1] != "completed"][:6]
    att = S.attendance_stats(S.student_attendance(user).filter(date__gte=today - timedelta(days=60)))
    overall = round(sum(r["avg"] for r in averages) / len(averages), 2) if averages else None
    return render(request, "school/overview.html", {
        "profile": profile, "today": today, "lessons": S.lessons_for_day(user, today, profile),
        "recent_grades": grades[:8], "homework": homework, "attendance": att, "averages": averages, "overall": overall,
        "announcements": S.student_announcements(user, profile)[:4],
        "exams": S.student_exams(user, profile).filter(date__gte=today)[:4],
        "chart": {"labels": [r["subject"].name for r in averages], "values": [r["avg"] for r in averages]},
        "integration": edonish.integration_for(user),
        "activity": _recent_activity(user, profile)})


def _recent_activity(user, profile):
    items = []
    for g in S.student_grades(user)[:5]:
        items.append((g.created_at, "bi-bar-chart-line", _("Оценка %(v)s · %(s)s") % {"v": g.value.normalize(), "s": g.subject}, g.get_source_display()))
    for h in S.student_homework(user, profile).order_by("-created_at")[:5]:
        items.append((h.created_at, "bi-house-check", _("Задание: %s") % h.title, h.get_source_display()))
    for a in S.student_announcements(user, profile)[:3]:
        items.append((a.created_at, "bi-megaphone", a.title, _("Объявление")))
    return sorted(items, key=lambda x: x[0], reverse=True)[:8]


# ---------------- grades ----------------
@school_view
def grades(request):
    if request.school_role == "teacher":
        return redirect("school:journal")
    user = request.user
    qs = S.student_grades(user)
    subjects = S.student_subjects(user, request.school_profile)
    subject_id = request.GET.get("subject")
    selected = subjects.filter(pk=subject_id).first() if subject_id else None
    form = PersonalGradeForm(request.POST or None, subjects=subjects)
    if request.method == "POST" and form.is_valid():
        g = form.save(commit=False)
        g.student = g.owner = g.created_by = user
        g.source = Source.MANUAL
        g.save()
        messages.success(request, _("Оценка добавлена в личный дневник (помечена как «Добавлено вручную»)."))
        return redirect("school:grades")
    all_grades = list(qs)
    averages = S.subject_averages(all_grades)
    shown = [g for g in all_grades if not selected or g.subject_id == selected.pk]
    history = sorted([g for g in shown], key=lambda g: g.date)[-40:]
    for g in shown:
        g.cls = S.grade_class(g.value, g.scale_max)
    return render(request, "school/grades.html", {
        "averages": averages, "grades": shown[:200], "subjects": subjects, "selected": selected, "form": form,
        "overall": round(sum(r["avg"] for r in averages) / len(averages), 2) if averages else None,
        "chart": {"labels": [r["subject"].name for r in averages], "values": [r["avg"] for r in averages]},
        "history": {"labels": [g.date.strftime("%d.%m") for g in history], "values": [round(float(g.value) * 5 / g.scale_max, 2) for g in history]}})


@school_view
@require_POST
def grade_delete(request, pk):
    g = get_object_or_404(SchoolGrade, pk=pk, owner=request.user)  # only personal/imported records of the owner
    g.delete()
    return redirect("school:grades")


# ---------------- homework ----------------
@school_view
def homework(request):
    today = timezone.localdate()
    kind = request.GET.get("kind") if request.GET.get("kind") in SchoolHomework.Kind.values else ""
    if request.school_role == "teacher":
        st = request.user.school_teacher
        items = (SchoolHomework.objects.filter(teacher=st, owner__isnull=True).select_related("subject", "school_class")
                 .annotate(done=Count("progress", filter=Q(progress__status=HomeworkProgress.Status.COMPLETED)),
                           checked=Count("progress", filter=Q(progress__grade__isnull=False) | ~Q(progress__teacher_comment="")))
                 .order_by("-due_date"))
        if kind:
            items = items.filter(kind=kind)
        sizes = {c.pk: S.class_students(c).count() for c in {h.school_class for h in items if h.school_class}}
        rows = [(h, sizes.get(h.school_class_id, 0)) for h in items[:300]]
        return render(request, "school/homework_teacher.html", {"rows": rows, "today": today, "kind": kind})
    user, profile = request.user, request.school_profile
    qs = S.student_homework(user, profile).order_by("-due_date")
    if kind:
        qs = qs.filter(kind=kind)
    progress = {p.homework_id: p for p in HomeworkProgress.objects.filter(student=user)}
    rows = [(h, S.homework_status(h, progress.get(h.pk), today), progress.get(h.pk)) for h in qs[:300]]
    status = request.GET.get("status")
    if status:
        rows = [r for r in rows if r[1] == status]
    counts = {}
    for _h, st, _p in [(h, S.homework_status(h, progress.get(h.pk), today), None) for h in qs[:300]]:
        counts[st] = counts.get(st, 0) + 1
    return render(request, "school/homework.html", {"rows": rows, "status": status, "counts": counts, "kind": kind})


@school_view
def homework_create(request):
    user = request.user
    if request.school_role == "teacher":
        pairs = S.teacher_pairs(user)
        form = TeacherHomeworkForm(request.POST or None, request.FILES or None, pairs=pairs)
        if request.method == "POST" and form.is_valid():
            pair = _pair(request, form.cleaned_data["pair"])
            hw = form.save(commit=False)
            hw.school_class, hw.subject, hw.teacher, hw.source, hw.created_by = pair.school_class, pair.subject, user.school_teacher, Source.SCHOOL, user
            hw.save()
            notify(list(S.class_students(pair.school_class)), Notification.Kind.ASSIGNMENT, _("Школа: новое задание по предмету «%s»") % pair.subject,
                   hw.title, hw.get_absolute_url())
            messages.success(request, _("Задание опубликовано для класса."))
            return redirect(hw)
        return render(request, "school/form.html", {"form": form, "title": _("Новое задание"), "multipart": True})
    form = HomeworkForm(request.POST or None, request.FILES or None, subjects=S.student_subjects(user, request.school_profile))
    if request.method == "POST" and form.is_valid():
        hw = form.save(commit=False)
        hw.owner, hw.source, hw.created_by = user, Source.MANUAL, user
        hw.save()
        messages.success(request, _("Задание добавлено в личный список."))
        return redirect(hw)
    return render(request, "school/form.html", {"form": form, "title": _("Добавить задание вручную"), "multipart": True,
                                                "hint": _("Задание будет видно только вам и помечено как «Добавлено вручную».")})


def _homework_for(request, pk):
    hw = get_object_or_404(SchoolHomework.objects.select_related("subject", "teacher", "school_class"), pk=pk)
    if request.school_role == "teacher":
        if hw.owner_id or not S.teacher_can(request.user, hw.school_class, hw.subject):
            raise Http404
    elif not S.student_homework(request.user, request.school_profile).filter(pk=hw.pk).exists():
        raise Http404  # never reveal another class's or student's homework
    return hw


@school_view
def homework_detail(request, pk):
    hw = _homework_for(request, pk)
    if request.school_role == "teacher":
        return _homework_teacher_detail(request, hw)
    progress, _c = HomeworkProgress.objects.get_or_create(homework=hw, student=request.user)
    was_completed = progress.status == HomeworkProgress.Status.COMPLETED
    form = ProgressForm(request.POST or None, request.FILES or None, instance=progress)
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False)
        if request.POST.get("submit_work"):
            p.status = HomeworkProgress.Status.COMPLETED
        p.completed_at = (p.completed_at or timezone.now()) if p.status == HomeworkProgress.Status.COMPLETED else None
        p.save()
        if p.status == HomeworkProgress.Status.COMPLETED and not was_completed and hw.teacher_id and hw.teacher.user_id and not hw.owner_id:
            notify([hw.teacher.user], Notification.Kind.ASSIGNMENT, _("Работа сдана: %(t)s") % {"t": hw.title},
                   f"{request.user.display_name} · {hw.school_class}", hw.get_absolute_url())
        messages.success(request, _("Работа сдана учителю.") if p.status == HomeworkProgress.Status.COMPLETED and not hw.owner_id
                         else _("Сохранено."))
        return redirect(hw)
    textbooks = [t for subj, items in S.match_textbooks(request.school_profile) if subj.pk == hw.subject_id for t, _r, _e in items]
    return render(request, "school/homework_detail.html", {"hw": hw, "progress": progress, "form": form,
                                                           "status": S.homework_status(hw, progress), "textbooks": textbooks})


def _homework_teacher_detail(request, hw):
    students = list(S.class_students(hw.school_class).order_by("last_name", "first_name")) if hw.school_class else []
    progress = {p.student_id: p for p in HomeworkProgress.objects.filter(homework=hw).select_related("grade")}
    if request.method == "POST":
        form = CheckWorkForm(request.POST)
        if form.is_valid():
            student = next((u for u in students if u.pk == form.cleaned_data["student"]), None)
            if student is None:
                raise Http404
            p, _c = HomeworkProgress.objects.get_or_create(homework=hw, student=student)
            value, comment = form.cleaned_data["value"], form.cleaned_data["comment"]
            if value:
                g = p.grade or SchoolGrade(student=student, subject=hw.subject, source=Source.SCHOOL, created_by=request.user)
                g.teacher, g.value, g.scale_max, g.date, g.kind = request.user.school_teacher, value, 5, timezone.localdate(), SchoolGrade.Kind.LESSON
                g.comment = (_("Задание: %s") % hw.title)[:255]
                g.save()
                p.grade = g
            p.teacher_comment = comment
            p.save()
            notify([student], Notification.Kind.GRADE, _("Учитель проверил работу: %(t)s") % {"t": hw.title},
                   (_("Оценка %(v)s") % {"v": value} if value else "") + (f" · {comment}" if comment else ""), hw.get_absolute_url())
            messages.success(request, _("Проверено: %s") % student.display_name)
        return redirect(hw)
    rows = [(u, progress.get(u.pk)) for u in students]
    done = sum(1 for _u, p in rows if p and p.status == HomeworkProgress.Status.COMPLETED)
    return render(request, "school/homework_detail.html", {"hw": hw, "teacher_view": True, "rows": rows, "done": done, "total": len(rows)})


@school_view
def homework_file(request, pk, kind):
    hw = _homework_for(request, pk)
    if kind == "attachment" and hw.attachment:
        f = hw.attachment
    elif kind == "work":
        if request.school_role == "teacher":
            p = HomeworkProgress.objects.filter(homework=hw, student_id=request.GET.get("student") or 0,
                                                status=HomeworkProgress.Status.COMPLETED).first()
        else:
            p = HomeworkProgress.objects.filter(homework=hw, student=request.user).first()
        if not p or not p.work_file:
            raise Http404
        f = p.work_file
    else:
        raise Http404
    return FileResponse(f.open("rb"), as_attachment=True, filename=f.name.rsplit("/", 1)[-1])


@school_view
@require_POST
def homework_delete(request, pk):
    hw = get_object_or_404(SchoolHomework, pk=pk)
    if not (hw.owner_id == request.user.id or (request.school_role == "teacher" and hw.teacher_id == request.user.school_teacher.pk)):
        raise Http404
    hw.delete()
    return redirect("school:homework")


# ---------------- timetable ----------------
@school_view
def timetable(request):
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    try:
        week_start += timedelta(weeks=int(request.GET.get("week", 0)))
    except ValueError:
        pass
    days = [week_start + timedelta(days=i) for i in range(6)]
    if request.school_role == "teacher":
        entries = TimetableEntry.objects.filter(teacher=request.user.school_teacher, owner__isnull=True).select_related("subject", "school_class")
    else:
        entries = S.student_timetable(request.user, request.school_profile)
    entries = list(entries)
    changes = {(c.entry_id, c.date): c for c in TimetableChange.objects.filter(entry__in=entries, date__range=(days[0], days[-1])).select_related("new_subject", "new_teacher")}
    max_n = max([e.lesson_number for e in entries] + [6])
    grid = []
    for n in range(1, max_n + 1):
        row = []
        for i, d in enumerate(days):
            cell = [(e, changes.get((e.pk, d))) for e in entries if e.weekday == i and e.lesson_number == n]
            row.append(cell)
        grid.append((n, row))
    form = None
    if request.school_role == "student":
        form = TimetableEntryForm(request.POST or None, subjects=S.student_subjects(request.user, request.school_profile))
        if request.method == "POST" and form.is_valid():
            e = form.save(commit=False)
            e.owner, e.source, e.created_by = request.user, Source.MANUAL, request.user
            e.save()
            messages.success(request, _("Урок добавлен в личное расписание."))
            return redirect("school:timetable")
    exams = (S.student_exams(request.user, request.school_profile) if request.school_role == "student" else
             SchoolExam.objects.filter(school_class__in=S.teacher_classes(request.user))).filter(date__range=(days[0], days[-1] + timedelta(days=21)))
    week_changes = [c for c in changes.values()]
    return render(request, "school/timetable.html", {"days": days, "grid": grid, "today": today, "form": form, "exams": exams[:8],
                                                     "week": int(request.GET.get("week", 0) or 0), "changes": week_changes,
                                                     "today_lessons": S.lessons_for_day(request.user, today, request.school_profile) if request.school_role == "student" else None})


# ---------------- attendance ----------------
@school_view
def attendance(request):
    if request.school_role == "teacher":
        return redirect("school:attendance_take")
    user = request.user
    qs = S.student_attendance(user)
    form = AttendanceForm(request.POST or None, subjects=S.student_subjects(user, request.school_profile))
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        a.student = a.owner = a.created_by = user
        a.source = Source.MANUAL
        a.save()
        messages.success(request, _("Запись добавлена (помечена как «Добавлено вручную»)."))
        return redirect("school:attendance")
    months = []
    for row in qs.dates("date", "month", order="DESC")[:6]:
        mqs = qs.filter(date__year=row.year, date__month=row.month)
        months.append({"label": f"{calendar.month_name[row.month]} {row.year}", "stats": S.attendance_stats(mqs)})
    return render(request, "school/attendance.html", {"stats": S.attendance_stats(qs), "months": months, "records": qs[:150], "form": form,
                                                      "chart": {"labels": [m["label"] for m in reversed(months)],
                                                                "values": [m["stats"]["rate"] or 0 for m in reversed(months)]}})


@school_view
def attendance_take(request):
    teacher_only(request)
    pairs = S.teacher_pairs(request.user)
    pair = _pair(request, request.GET.get("pair") or request.POST.get("pair")) if (request.GET.get("pair") or request.POST.get("pair")) else None
    day = request.GET.get("date") or request.POST.get("date") or timezone.localdate().isoformat()
    lesson = request.GET.get("lesson") or request.POST.get("lesson") or "1"
    students = list(S.class_students(pair.school_class)) if pair else []
    try:
        day_obj, lesson_no = date.fromisoformat(day), int(lesson)
    except ValueError:
        raise PermissionDenied
    if request.method == "POST" and pair:
        saved = 0
        for st in students:
            status = request.POST.get(f"s{st.pk}")
            if status in SchoolAttendance.Status.values:
                SchoolAttendance.objects.update_or_create(student=st, date=day_obj, lesson_number=lesson_no, subject=pair.subject, source=Source.SCHOOL,
                                                          owner=None, defaults={"status": status, "created_by": request.user,
                                                                                "minutes_late": int(request.POST.get(f"m{st.pk}") or 0)})
                saved += 1
        messages.success(request, _("Посещаемость сохранена: %d учеников.") % saved)
        return redirect(f"{request.path}?pair={pair.school_class_id}:{pair.subject_id}&date={day}&lesson={lesson_no}")
    existing = {a.student_id: a for a in SchoolAttendance.objects.filter(date=day_obj, lesson_number=lesson_no, subject=pair.subject, source=Source.SCHOOL)} if pair else {}
    return render(request, "school/attendance_take.html", {"pairs": pairs, "pair": pair, "students": [(s, existing.get(s.pk)) for s in students],
                                                           "day": day, "lesson": lesson_no, "statuses": SchoolAttendance.Status.choices})


# ---------------- teacher journal ----------------
@school_view
def journal(request):
    teacher_only(request)
    pairs = S.teacher_pairs(request.user)
    pair = _pair(request, request.GET.get("pair") or request.POST.get("pair")) if (request.GET.get("pair") or request.POST.get("pair")) else None
    if request.method == "POST" and pair:
        student = get_object_or_404(S.class_students(pair.school_class), pk=request.POST.get("student"))
        try:
            from decimal import Decimal

            value = Decimal(request.POST.get("value", "").replace(",", "."))
            if not (0 <= value <= 5):
                raise ValueError
            g = SchoolGrade.objects.create(student=student, subject=pair.subject, teacher=request.user.school_teacher, value=value, scale_max=5,
                                           date=date.fromisoformat(request.POST.get("date") or timezone.localdate().isoformat()),
                                           kind=request.POST.get("kind") if request.POST.get("kind") in SchoolGrade.Kind.values else "lesson",
                                           comment=request.POST.get("comment", "")[:255], source=Source.SCHOOL, created_by=request.user)
            notify(student, Notification.Kind.GRADE, _("Школа: новая оценка по предмету «%s»") % pair.subject, str(g.value.normalize()), "/school/grades/")
            messages.success(request, _("Оценка выставлена: %(s)s — %(v)s") % {"s": student.display_name, "v": g.value.normalize()})
        except (ValueError, ArithmeticError):
            messages.error(request, _("Оценка должна быть числом от 0 до 5."))
        return redirect(f"{request.path}?pair={pair.school_class_id}:{pair.subject_id}")
    rows = []
    if pair:
        grades = SchoolGrade.objects.filter(subject=pair.subject, student__school_profile__school_class=pair.school_class, owner__isnull=True).order_by("date")
        by_student = {}
        for g in grades:
            g.cls = S.grade_class(g.value, g.scale_max)
            by_student.setdefault(g.student_id, []).append(g)
        for st in S.class_students(pair.school_class):
            gs = by_student.get(st.pk, [])
            avg = round(sum(float(g.value) * 5 / g.scale_max for g in gs) / len(gs), 2) if gs else None
            rows.append((st, gs[-10:], avg))
    return render(request, "school/journal.html", {"pairs": pairs, "pair": pair, "rows": rows, "kinds": SchoolGrade.Kind.choices,
                                                   "today": timezone.localdate()})


# ---------------- subjects / teachers / exams / announcements ----------------
@school_view
def subjects(request):
    if request.school_role == "teacher":
        subs = SchoolSubject.objects.filter(class_subjects__teacher=request.user.school_teacher).distinct()
        return render(request, "school/subjects.html", {"rows": [(s, None, None) for s in subs]})
    user, profile = request.user, request.school_profile
    averages = {r["subject"].pk: r for r in S.subject_averages(list(S.student_grades(user)))}
    teachers = {cs.subject_id: cs.teacher for cs in ClassSubject.objects.filter(school_class=profile.school_class).select_related("teacher")}
    rows = [(s, averages.get(s.pk), teachers.get(s.pk)) for s in S.student_subjects(user, profile)]
    return render(request, "school/subjects.html", {"rows": rows})


@school_view
def subject_detail(request, pk):
    user, profile = request.user, request.school_profile
    if request.school_role == "teacher":
        subj = get_object_or_404(SchoolSubject, pk=pk, class_subjects__teacher=user.school_teacher)
        return render(request, "school/subject.html", {"subject": subj, "teacher_view": True})
    subj = get_object_or_404(S.student_subjects(user, profile), pk=pk)
    grades = list(S.student_grades(user).filter(subject=subj))
    for g in grades:
        g.cls = S.grade_class(g.value, g.scale_max)
    avg = S.subject_averages(grades)
    cs = ClassSubject.objects.filter(school_class=profile.school_class, subject=subj).select_related("teacher").first()
    textbooks = next((items for s, items in S.match_textbooks(profile) if s.pk == subj.pk), [])
    return render(request, "school/subject.html", {
        "subject": subj, "grades": grades[:50], "avg": avg[0] if avg else None, "teacher": cs.teacher if cs else None,
        "homework": S.student_homework(user, profile).filter(subject=subj).order_by("-due_date")[:10],
        "exams": S.student_exams(user, profile).filter(subject=subj, date__gte=timezone.localdate())[:5], "textbooks": textbooks})


@school_view
def teachers(request):
    from apps.notifications.services import can_message

    if request.school_role == "teacher":
        st = request.user.school_teacher
        items = SchoolTeacher.objects.filter(school=st.school).prefetch_related("subjects")
        return render(request, "school/teachers.html", {"items": [(t, [], False) for t in items]})
    cls = request.school_profile.school_class
    load = ClassSubject.objects.filter(school_class=cls).select_related("teacher", "subject")
    teachers_map = {}
    for cs in load:
        if cs.teacher:
            teachers_map.setdefault(cs.teacher, []).append(cs.subject)
    items = [(t, subs, bool(t.user_id and can_message(request.user, t.user))) for t, subs in teachers_map.items()]
    return render(request, "school/teachers.html", {"items": items, "homeroom": cls.homeroom_teacher})


@school_view
def exams(request):
    today = timezone.localdate()
    if request.school_role == "teacher":
        pairs = S.teacher_pairs(request.user)
        qs = SchoolExam.objects.filter(school_class__in=S.teacher_classes(request.user), owner__isnull=True).select_related("subject", "school_class")
        form = ExamForm(request.POST or None, subjects=SchoolSubject.objects.filter(pk__in=pairs.values("subject_id")))
        pair_value = request.POST.get("pair")
        if request.method == "POST" and form.is_valid() and pair_value:
            pair = _pair(request, pair_value)
            ex = form.save(commit=False)
            ex.school_class, ex.subject, ex.source, ex.created_by = pair.school_class, pair.subject, Source.SCHOOL, request.user
            ex.save()
            notify(list(S.class_students(pair.school_class)), Notification.Kind.ASSIGNMENT, _("Школа: %s") % ex.title, ex.date.strftime("%d.%m.%Y"), "/school/exams/")
            messages.success(request, _("Контрольная добавлена в расписание класса."))
            return redirect("school:exams")
        return render(request, "school/exams.html", {"items": qs, "form": form, "pairs": pairs, "today": today})
    qs = S.student_exams(request.user, request.school_profile)
    form = ExamForm(request.POST or None, subjects=S.student_subjects(request.user, request.school_profile))
    if request.method == "POST" and form.is_valid():
        ex = form.save(commit=False)
        ex.owner, ex.source, ex.created_by = request.user, Source.MANUAL, request.user
        ex.save()
        return redirect("school:exams")
    return render(request, "school/exams.html", {"items": qs, "form": form, "today": today})


@school_view
def announcements(request):
    if request.school_role == "teacher":
        classes = S.teacher_classes(request.user)
        form = AnnouncementForm(request.POST or None, classes=classes)
        if request.method == "POST" and form.is_valid():
            a = form.save(commit=False)
            a.school, a.author, a.source = a.school_class.school, request.user, Source.SCHOOL
            a.save()
            notify(list(S.class_students(a.school_class)), Notification.Kind.ANNOUNCEMENT, a.title, a.body[:200], "/school/announcements/")
            messages.success(request, _("Объявление отправлено классу."))
            return redirect("school:announcements")
        items = SchoolAnnouncement.objects.filter(Q(school_class__in=classes) | Q(author=request.user)).distinct()
        return render(request, "school/announcements.html", {"items": items, "form": form})
    return render(request, "school/announcements.html", {"items": S.student_announcements(request.user, request.school_profile)})


# ---------------- eDonish Connect ----------------
@login_required
def edonish_page(request):
    user = request.user
    if user.is_platform_admin:
        return redirect("school:admin_integrations")
    integration = edonish.integration_for(user)
    profile = S.profile_for(user)
    form = FileImportForm()
    return render(request, "school/edonish.html", {
        "integration": integration, "profile": profile, "official": edonish.official_available(), "form": form,
        "history": integration.history.all()[:10] if integration.pk else [], "imports": user.school_imports.all()[:10],
        "datasets": DATASETS, "is_student": user.is_student})


@login_required
@require_POST
def edonish_action(request, action):
    user = request.user
    if not user.is_student:
        raise PermissionDenied
    integration = edonish.integration_for(user)
    profile = S.profile_for(user)
    if action == "connect":
        if not edonish.official_available():
            integration.mode, integration.status = integration.Mode.FILE_IMPORT, integration.Status.FILE_IMPORT
            integration.consent_at = timezone.now()
            integration.save()
            messages.info(request, _("Официальный API eDonish недоступен. Включён режим импорта файлов — данные будут помечены как «Импорт файла»."))
        else:
            import secrets

            state = secrets.token_urlsafe(24)
            request.session["edonish_state"] = state
            client = edonish.get_official_client()
            return redirect(client.authorization_url(state, request.build_absolute_uri("/settings/integrations/edonish/callback/")))
    elif action == "sync":
        try:
            h = edonish.sync_now(integration)
            messages.success(request, _("Синхронизация завершена: %d записей.") % (h.created + h.updated))
        except OfficialAPIUnavailable:
            messages.error(request, _("Синхронизация невозможна: официальный API eDonish не подключён. Используйте импорт файла."))
        except AuthorizationExpired:
            messages.error(request, _("Авторизация eDonish истекла. Подключитесь заново."))
        except Exception as exc:  # noqa: BLE001
            messages.error(request, _("Ошибка синхронизации: %s") % str(exc)[:200])
    elif action == "disconnect":
        edonish.disconnect(integration)
        log_action(user, "school.edonish.disconnect", "eDonish disconnected", integration, request)
        messages.success(request, _("Подключение отключено. Ранее импортированные данные сохранены; их можно удалить ниже."))
    elif action == "import":
        if not profile or not profile.is_complete:
            messages.error(request, _("Сначала укажите школу и класс."))
            return redirect("school:setup")
        form = FileImportForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                h = Importer(school=profile.school, user=user, owner=user, student=user, integration=integration).run(form.cleaned_data["dataset"], form.cleaned_data["file"])
                integration.last_sync_at = timezone.now()
                if integration.status in (integration.Status.NOT_CONNECTED, integration.Status.DISCONNECTED):
                    integration.status, integration.mode = integration.Status.FILE_IMPORT, integration.Mode.FILE_IMPORT
                integration.save()
                messages.success(request, _("Импорт: добавлено %(c)d, обновлено %(u)d, пропущено %(s)d.") % {"c": h.created, "u": h.updated, "s": h.skipped})
                for err in h.errors[:5]:
                    messages.warning(request, err)
            except ImportError_ as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, _("Проверьте форму импорта."))
    elif action == "purge":
        n = 0
        for model in (SchoolGrade, SchoolHomework, TimetableEntry, SchoolAttendance, SchoolExam):
            n += model.objects.filter(owner=user, source=Source.IMPORT).delete()[0]
        messages.success(request, _("Удалено импортированных записей: %d") % n)
    else:
        raise Http404
    return redirect("school:edonish")


@login_required
def edonish_callback(request):
    """OAuth-style callback, active only when an official client is configured."""
    if not edonish.official_available() or request.GET.get("state") != request.session.pop("edonish_state", None):
        raise PermissionDenied
    integration = edonish.integration_for(request.user)
    try:
        tokens = edonish.get_official_client().exchange_code(request.GET.get("code", ""), request.build_absolute_uri(request.path))
        edonish.store_tokens(integration, tokens)
        integration.consent_at = timezone.now()
        integration.save(update_fields=["consent_at"])
        messages.success(request, _("eDonish подключён."))
    except Exception as exc:  # noqa: BLE001
        integration.status, integration.last_error = integration.Status.ERROR, str(exc)[:500]
        integration.save()
        messages.error(request, _("Не удалось подключить eDonish."))
    return redirect("school:edonish")


@login_required
def import_template(request, dataset):
    spec = DATASETS.get(dataset)
    if not spec:
        raise Http404
    resp = HttpResponse(spec["example"] + "\n", content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="eduverse-{dataset}-template.csv"'
    return resp


# ---------------- Smart School Library ----------------
@school_view
def library(request):
    profile = request.school_profile
    matched = S.match_textbooks(profile) if request.school_role == "student" else []
    qs = SchoolTextbook.objects.filter(verification=SchoolTextbook.Verification.VERIFIED)
    grade, lang, q = request.GET.get("grade"), request.GET.get("lang"), request.GET.get("q", "").strip()
    if grade:
        qs = qs.filter(grade=grade)
    if lang:
        qs = qs.filter(language=lang)
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(subject_name__icontains=q) | Q(authors__icontains=q))
    from apps.reader.models import Favorite, ReadingProgress

    favs = set(Favorite.objects.filter(user=request.user, textbook__isnull=False).values_list("textbook_id", flat=True))
    progress = {p.textbook_id: p for p in ReadingProgress.objects.filter(user=request.user, textbook__isnull=False)}
    return render(request, "school/library.html", {
        "matched": matched, "catalog": qs[:60], "profile": profile, "missing": S.missing_profile_fields(profile) if profile else [],
        "favs": favs, "progress": progress, "grade": grade, "lang": lang, "q": q, "languages": SchoolTextbook._meta.get_field("language").choices})


@school_view
def textbook(request, pk):
    tb = get_object_or_404(SchoolTextbook.objects.select_related("curriculum"), pk=pk, verification=SchoolTextbook.Verification.VERIFIED)
    reason = None
    if request.school_role == "student":
        for _s, items in S.match_textbooks(request.school_profile):
            for t, r, e in items:
                if t.pk == tb.pk:
                    reason = (r, e)
    return render(request, "school/textbook.html", {"tb": tb, "reason": reason})
