"""SCHOOL business rules: data visibility, teacher scope, summaries and textbook matching.

Visibility rules (enforced here and used by every view):
  * a student sees records of their own class (owner IS NULL) plus their own private records (owner = student);
  * per-student records (grades, attendance) are always filtered by student = request.user;
  * a school teacher sees/edits only classes+subjects they teach (ClassSubject) or their homeroom class;
  * platform admins manage structure (schools, classes, subjects, textbooks) but never see integration tokens.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import (ClassSubject, ClassTextbook, HomeworkProgress, SchoolAnnouncement, SchoolAttendance, SchoolClass,
                     SchoolExam, SchoolGrade, SchoolHomework, SchoolStudentProfile, SchoolSubject, SchoolTextbook,
                     TimetableChange, TimetableEntry)


def profile_for(user):
    if not user.is_authenticated or not user.is_student:
        return None
    return SchoolStudentProfile.objects.filter(user=user).select_related("school", "school_class", "school_class__curriculum").first()


def class_or_own(qs, user, profile):
    cond = Q(owner=user)
    if profile and profile.school_class_id:
        cond |= Q(school_class=profile.school_class, owner__isnull=True)
    return qs.filter(cond)


def student_homework(user, profile=None):
    profile = profile or profile_for(user)
    return class_or_own(SchoolHomework.objects.select_related("subject", "teacher"), user, profile)


def student_timetable(user, profile=None):
    profile = profile or profile_for(user)
    return class_or_own(TimetableEntry.objects.select_related("subject", "teacher"), user, profile)


def student_exams(user, profile=None):
    profile = profile or profile_for(user)
    return class_or_own(SchoolExam.objects.select_related("subject"), user, profile)


def student_grades(user):
    return SchoolGrade.objects.filter(student=user).filter(Q(owner__isnull=True) | Q(owner=user)).select_related("subject", "teacher")


def student_attendance(user):
    return SchoolAttendance.objects.filter(student=user).filter(Q(owner__isnull=True) | Q(owner=user)).select_related("subject")


def student_subjects(user, profile=None):
    profile = profile or profile_for(user)
    ids = set()
    if profile and profile.school_class_id:
        ids |= set(ClassSubject.objects.filter(school_class=profile.school_class).values_list("subject_id", flat=True))
    ids |= set(SchoolGrade.objects.filter(student=user).values_list("subject_id", flat=True))
    ids |= set(SchoolHomework.objects.filter(owner=user).values_list("subject_id", flat=True))
    ids |= set(TimetableEntry.objects.filter(owner=user).values_list("subject_id", flat=True))
    return SchoolSubject.objects.filter(id__in=ids).order_by("name")


def student_announcements(user, profile=None):
    profile = profile or profile_for(user)
    if not profile or not profile.school_id:
        return SchoolAnnouncement.objects.none()
    return SchoolAnnouncement.objects.filter(school=profile.school).filter(
        Q(school_class__isnull=True) | Q(school_class=profile.school_class)).select_related("school_class")


def homework_status(hw, progress, today=None):
    today = today or timezone.localdate()
    status = progress.status if progress else HomeworkProgress.Status.NEW
    if status != HomeworkProgress.Status.COMPLETED and hw.due_date < today:
        return "overdue"
    return status


def open_homework_count(user):
    today = timezone.localdate()
    done = set(HomeworkProgress.objects.filter(student=user, status="completed").values_list("homework_id", flat=True))
    return student_homework(user).filter(due_date__gte=today - timedelta(days=14)).exclude(id__in=done).count()


def lessons_for_day(user, day, profile=None):
    weekday = day.weekday()
    entries = list(student_timetable(user, profile).filter(weekday=weekday).order_by("lesson_number"))
    changes = {c.entry_id: c for c in TimetableChange.objects.filter(entry__in=entries, date=day).select_related("new_subject", "new_teacher")}
    return [(e, changes.get(e.pk)) for e in entries]


def grade_class(value, scale_max=5):
    pct = float(value) * 100 / (scale_max or 5)
    return "g5" if pct >= 85 else "g4" if pct >= 65 else "g3" if pct >= 45 else "g2"


def subject_averages(grades):
    out = {}
    for g in grades:
        key = g.subject_id
        d = out.setdefault(key, {"subject": g.subject, "values": [], "sum5": Decimal(0)})
        d["values"].append(g)
        d["sum5"] += g.value * 5 / g.scale_max
    rows = []
    for d in out.values():
        avg = round(float(d["sum5"]) / len(d["values"]), 2)
        rows.append({"subject": d["subject"], "count": len(d["values"]), "avg": avg, "cls": grade_class(avg, 5), "last": d["values"][:8]})
    return sorted(rows, key=lambda r: r["subject"].name)


def attendance_stats(qs):
    total = qs.count()
    by = dict(qs.values_list("status").annotate(n=Count("id")))
    present = by.get("present", 0) + by.get("late", 0)
    return {"total": total, "present": by.get("present", 0), "absent": by.get("absent", 0), "excused": by.get("excused", 0),
            "late": by.get("late", 0), "rate": round(present * 100 / total) if total else None}


def hub_summary(user):
    if user.is_platform_admin:
        from .models import School

        return {"needs_setup": False, "profile": None,
                "kpis": [(School.objects.count(), _("школ")), (SchoolStudentProfile.objects.count(), _("учеников")),
                         (SchoolTextbook.objects.filter(verification="verified").count(), _("учебников"))]}
    st = user.school_teacher
    if st:
        classes = teacher_classes(user)
        return {"needs_setup": False, "profile": None,
                "kpis": [(classes.count(), _("классов")), (ClassSubject.objects.filter(teacher=st).count(), _("нагрузка")),
                         (SchoolHomework.objects.filter(teacher=st, due_date__gte=timezone.localdate()).count(), _("заданий"))]}
    profile = profile_for(user)
    if not profile or not profile.is_complete:
        return {"needs_setup": True, "profile": profile, "kpis": [("—", _("уроков сегодня")), ("—", _("заданий")), ("—", _("ср. балл"))]}
    today = timezone.localdate()
    avg = student_grades(user).aggregate(a=Avg("value"))["a"]
    return {"needs_setup": False, "profile": profile,
            "kpis": [(len(lessons_for_day(user, today, profile)), _("уроков сегодня")), (open_homework_count(user), _("заданий")),
                     (f"{avg:.1f}" if avg else "—", _("ср. балл"))]}


# ---------------- school teachers ----------------
def teacher_classes(user):
    st = user.school_teacher
    if not st:
        return SchoolClass.objects.none()
    return SchoolClass.objects.filter(Q(class_subjects__teacher=st) | Q(homeroom_teacher=st)).distinct().select_related("school")


def teacher_pairs(user):
    """(class, subject) pairs the teacher may grade / set homework for."""
    st = user.school_teacher
    if not st:
        return ClassSubject.objects.none()
    return ClassSubject.objects.filter(teacher=st).select_related("school_class", "subject")


def teacher_can(user, school_class, subject):
    return teacher_pairs(user).filter(school_class=school_class, subject=subject).exists()


def class_students(school_class):
    from apps.accounts.models import User

    return User.objects.filter(school_profile__school_class=school_class, is_active=True).order_by("last_name", "first_name")


# ---------------- Smart School Library: textbook matching ----------------
def match_textbooks(profile):
    """Return [(subject, [(textbook, reason)])] for the student's class.

    Evidence levels, strongest first:
      class    — a ClassTextbook link confirmed by the school/admin for this very class;
      program  — same grade + language (+ curriculum when the class has one) + subject code, from a
                 verified catalogue entry. Shown as "matches your programme", never as "your school's textbook".
    Unverified catalogue entries are never matched automatically.
    """
    if not profile or not profile.school_class_id:
        return []
    cls = profile.school_class
    subjects = list(SchoolSubject.objects.filter(class_subjects__school_class=cls).distinct().order_by("name"))
    linked = {}
    for link in ClassTextbook.objects.filter(school_class=cls).select_related("textbook", "subject"):
        linked.setdefault(link.subject_id, []).append((link.textbook, "class", link.evidence))
    result = []
    for subj in subjects:
        items = list(linked.get(subj.pk, []))
        seen = {t.pk for t, _r, _e in items}
        qs = SchoolTextbook.objects.filter(verification=SchoolTextbook.Verification.VERIFIED, grade=cls.grade, language=cls.language, subject_code=subj.code)
        if cls.curriculum_id:
            qs = qs.filter(Q(curriculum=cls.curriculum) | Q(curriculum__isnull=True))
        for t in qs:
            if t.pk not in seen:
                items.append((t, "program", t.source_name))
        result.append((subj, items))
    return result


def missing_profile_fields(profile):
    missing = []
    if not profile or not profile.school_id:
        missing.append(_("школа"))
    if not profile or not profile.school_class_id:
        missing.append(_("класс"))
    elif not profile.school_class.curriculum_id:
        missing.append(_("учебная программа класса (уточняет школа)"))
    return missing
