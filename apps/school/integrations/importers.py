"""Import of authorised school data files (CSV, UTF-8, ',' or ';').

Imported rows are labelled source="import". When a student imports, rows are private to that student
(owner = student); when an administrator imports for a class, rows belong to the class.
"""
import csv
import io
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import (SchoolAttendance, SchoolExam, SchoolGrade, SchoolHomework, SchoolSubject, SchoolSyncHistory,
                      SchoolTeacher, Source, TimetableEntry)

DATASETS = {
    "grades": {"label": _("Оценки"), "required": ["date", "subject", "value"],
               "optional": ["scale_max", "kind", "teacher", "comment", "external_id"],
               "example": "date,subject,value,scale_max,kind,teacher,comment\n2026-11-20,Алгебра,5,5,lesson,Каримова А.,Устный ответ"},
    "homework": {"label": _("Домашние задания"), "required": ["subject", "title", "due_date"],
                 "optional": ["description", "issue_date", "teacher", "external_id"],
                 "example": "subject,title,description,issue_date,due_date,teacher\nАлгебра,№ 245-250,Решить уравнения,2026-11-20,2026-11-22,Каримова А."},
    "timetable": {"label": _("Расписание"), "required": ["weekday", "lesson_number", "start_time", "end_time", "subject"],
                  "optional": ["teacher", "room"],
                  "example": "weekday,lesson_number,start_time,end_time,subject,teacher,room\n1,1,08:00,08:45,Алгебра,Каримова А.,214"},
    "attendance": {"label": _("Посещаемость"), "required": ["date", "status"],
                   "optional": ["subject", "lesson_number", "minutes_late", "note", "external_id"],
                   "example": "date,subject,lesson_number,status,minutes_late,note\n2026-11-19,Физика,3,absent,,болел"},
    "exams": {"label": _("Контрольные и экзамены"), "required": ["date", "subject", "title"],
              "optional": ["start_time", "room", "description"],
              "example": "date,subject,title,start_time,room\n2026-12-10,Алгебра,Контрольная работа №3,09:00,214"},
}
STATUS_ALIASES = {"present": "present", "п": "present", "+": "present", "absent": "absent", "н": "absent", "нб": "absent",
                  "excused": "excused", "у": "excused", "ув": "excused", "late": "late", "о": "late", "оп": "late"}
WEEKDAYS = {"пн": 0, "понедельник": 0, "mon": 0, "вт": 1, "вторник": 1, "tue": 1, "ср": 2, "среда": 2, "wed": 2,
            "чт": 3, "четверг": 3, "thu": 3, "пт": 4, "пятница": 4, "fri": 4, "сб": 5, "суббота": 5, "sat": 5}
MAX_ROWS = 5000


class ImportError_(Exception):
    pass


def _date(v):
    v = (v or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(_("неверная дата «%s»") % v)


def _time(v):
    v = (v or "").strip()
    for fmt in ("%H:%M", "%H.%M", "%H:%M:%S"):
        try:
            return datetime.strptime(v, fmt).time()
        except ValueError:
            continue
    raise ValueError(_("неверное время «%s»") % v)


def read_rows(uploaded):
    raw = uploaded.read()
    if len(raw) > 2 * 1024 * 1024:
        raise ImportError_(_("Файл больше 2 МБ."))
    text = raw.decode("utf-8-sig", errors="strict") if raw else ""
    if not text.strip():
        raise ImportError_(_("Файл пустой."))
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    reader.fieldnames = [(f or "").strip().lower() for f in (reader.fieldnames or [])]
    rows = list(reader)
    if len(rows) > MAX_ROWS:
        raise ImportError_(_("Слишком много строк (максимум %d).") % MAX_ROWS)
    return reader.fieldnames, rows


class Importer:
    def __init__(self, *, school, user, owner=None, school_class=None, student=None, mode="file_import", integration=None):
        self.school, self.user, self.owner, self.school_class = school, user, owner, school_class
        self.student = student
        self.history = SchoolSyncHistory(user=user, mode=mode, integration=integration)
        self._subjects, self._teachers = {}, {}

    def subject(self, name):
        name = (name or "").strip()
        if not name:
            raise ValueError(_("не указан предмет"))
        if name.lower() not in self._subjects:
            from django.utils.text import slugify

            subj = SchoolSubject.objects.filter(school=self.school, name__iexact=name).first()
            if subj is None:
                subj = SchoolSubject.objects.create(school=self.school, name=name[:120], code=slugify(name, allow_unicode=False)[:60] or "subject")
            self._subjects[name.lower()] = subj
        return self._subjects[name.lower()]

    def teacher(self, name):
        name = (name or "").strip()
        if not name:
            return None
        if name.lower() not in self._teachers:
            t = SchoolTeacher.objects.filter(school=self.school, full_name__iexact=name).first()
            if t is None and self.owner is None:  # only class-level imports may create teacher records
                t = SchoolTeacher.objects.create(school=self.school, full_name=name[:150], source=Source.IMPORT)
            self._teachers[name.lower()] = t
        return self._teachers[name.lower()]

    def common(self):
        return {"source": Source.IMPORT, "owner": self.owner, "created_by": self.user, "sync": self.history}

    def run(self, dataset, uploaded):
        if dataset not in DATASETS:
            raise ImportError_(_("Неизвестный тип данных."))
        spec = DATASETS[dataset]
        fields, rows = read_rows(uploaded)
        missing = [f for f in spec["required"] if f not in fields]
        if missing:
            raise ImportError_(_("Нет обязательных колонок: %s") % ", ".join(missing))
        self.history.dataset, self.history.file_name = dataset, getattr(uploaded, "name", "")[:255]
        self.history.save()
        handler = getattr(self, f"_row_{dataset}")
        with transaction.atomic():
            for i, row in enumerate(rows, start=2):
                try:
                    with transaction.atomic():
                        created = handler({k: (v or "").strip() for k, v in row.items() if k})
                    if created:
                        self.history.created += 1
                    else:
                        self.history.updated += 1
                except (ValueError, InvalidOperation) as exc:
                    self.history.skipped += 1
                    if len(self.history.errors) < 50:
                        self.history.errors.append(f"{_('Строка')} {i}: {exc}")
        self.history.status = SchoolSyncHistory.Status.SUCCESS if not self.history.skipped else (
            SchoolSyncHistory.Status.PARTIAL if self.history.created or self.history.updated else SchoolSyncHistory.Status.FAILED)
        self.history.finished_at = timezone.now()
        self.history.save()
        return self.history

    def _target_student(self):
        if self.student is None:
            raise ValueError(_("оценки и посещаемость импортируются только для конкретного ученика"))
        return self.student

    def _row_grades(self, r):
        value = Decimal(r["value"].replace(",", "."))
        scale = int(r.get("scale_max") or 5)
        if not (0 <= value <= scale):
            raise ValueError(_("оценка вне шкалы"))
        key = {"student": self._target_student(), "subject": self.subject(r["subject"]), "date": _date(r["date"]),
               "source": Source.IMPORT}
        if r.get("external_id"):
            key["external_id"] = r["external_id"][:80]
        else:
            key["value"] = value
        kind = r.get("kind") or "lesson"
        if kind not in SchoolGrade.Kind.values:
            raise ValueError(_("неизвестный тип оценки «%s»") % kind)
        _obj, created = SchoolGrade.objects.update_or_create(**key, defaults={
            "value": value, "scale_max": scale, "kind": kind, "teacher": self.teacher(r.get("teacher")),
            "comment": r.get("comment", "")[:255], **self.common()})
        return created

    def _row_homework(self, r):
        lookup = {"subject": self.subject(r["subject"]), "title": r["title"][:255], "due_date": _date(r["due_date"]),
                  "owner": self.owner, "school_class": self.school_class if self.owner is None else None, "source": Source.IMPORT}
        _obj, created = SchoolHomework.objects.update_or_create(**lookup, defaults={
            "description": r.get("description", ""), "issue_date": _date(r["issue_date"]) if r.get("issue_date") else timezone.localdate(),
            "teacher": self.teacher(r.get("teacher")), "external_id": r.get("external_id", "")[:80], "created_by": self.user, "sync": self.history})
        return created

    def _row_timetable(self, r):
        wd = r["weekday"].strip().lower()
        weekday = WEEKDAYS.get(wd, None)
        if weekday is None:
            if not wd.isdigit() or not 1 <= int(wd) <= 6:
                raise ValueError(_("день недели 1–6 или Пн–Сб"))
            weekday = int(wd) - 1
        lookup = {"weekday": weekday, "lesson_number": int(r["lesson_number"]), "owner": self.owner,
                  "school_class": self.school_class if self.owner is None else None}
        _obj, created = TimetableEntry.objects.update_or_create(**lookup, defaults={
            "subject": self.subject(r["subject"]), "start_time": _time(r["start_time"]), "end_time": _time(r["end_time"]),
            "teacher": self.teacher(r.get("teacher")), "room": r.get("room", "")[:20], **self.common()})
        return created

    def _row_attendance(self, r):
        status = STATUS_ALIASES.get(r["status"].strip().lower())
        if not status:
            raise ValueError(_("неизвестный статус «%s»") % r["status"])
        lookup = {"student": self._target_student(), "date": _date(r["date"]),
                  "lesson_number": int(r["lesson_number"]) if r.get("lesson_number") else None,
                  "subject": self.subject(r["subject"]) if r.get("subject") else None, "source": Source.IMPORT}
        _obj, created = SchoolAttendance.objects.update_or_create(**lookup, defaults={
            "status": status, "minutes_late": int(r.get("minutes_late") or 0), "note": r.get("note", "")[:255],
            "external_id": r.get("external_id", "")[:80], **self.common()})
        return created

    def _row_exams(self, r):
        lookup = {"subject": self.subject(r["subject"]), "date": _date(r["date"]), "title": r["title"][:200], "owner": self.owner,
                  "school_class": self.school_class if self.owner is None else None}
        _obj, created = SchoolExam.objects.update_or_create(**lookup, defaults={
            "start_time": _time(r["start_time"]) if r.get("start_time") else None, "room": r.get("room", "")[:20],
            "description": r.get("description", ""), **self.common()})
        return created
