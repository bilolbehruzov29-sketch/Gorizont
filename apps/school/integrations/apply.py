"""Write an official SyncPayload into the database (source='edonish', idempotent by external_id)."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from ..models import SchoolAttendance, SchoolGrade, SchoolHomework, SchoolSubject, SchoolSyncHistory, Source, TimetableEntry


@transaction.atomic
def apply_payload(payload, user, profile, history):
    if not profile or not profile.school_id:
        history.status, history.errors = SchoolSyncHistory.Status.FAILED, ["school profile is incomplete"]
        history.finished_at = timezone.now()
        history.save()
        return history
    school, cls = profile.school, profile.school_class
    subjects = {}

    def subject(name):
        key = name.strip().lower()
        if key not in subjects:
            subjects[key], _ = SchoolSubject.objects.get_or_create(school=school, name=name.strip()[:120],
                                                                   defaults={"code": slugify(name)[:60] or "subject"})
        return subjects[key]

    common = {"source": Source.EDONISH, "sync": history}
    for g in payload.grades:
        _o, c = SchoolGrade.objects.update_or_create(student=user, source=Source.EDONISH, external_id=g.external_id, defaults={
            "subject": subject(g.subject), "value": Decimal(str(g.value)), "scale_max": g.scale_max, "date": g.date, "kind": g.kind,
            "comment": g.comment[:255], "sync": history})
        history.created += int(c)
        history.updated += int(not c)
    for h in payload.homework:
        _o, c = SchoolHomework.objects.update_or_create(source=Source.EDONISH, external_id=h.external_id, school_class=cls, owner=None, defaults={
            "subject": subject(h.subject), "title": h.title[:255], "description": h.description, "due_date": h.due_date,
            "issue_date": h.issue_date or timezone.localdate(), "sync": history})
        history.created += int(c)
    if payload.timetable and cls:
        TimetableEntry.objects.filter(school_class=cls, source=Source.EDONISH).delete()
        for lsn in payload.timetable:
            TimetableEntry.objects.create(school_class=cls, subject=subject(lsn.subject), weekday=lsn.weekday, lesson_number=lsn.lesson_number,
                                          start_time=lsn.start_time, end_time=lsn.end_time, room=lsn.room[:20], **common)
    for a in payload.attendance:
        SchoolAttendance.objects.update_or_create(student=user, source=Source.EDONISH, external_id=a.external_id, defaults={
            "date": a.date, "status": a.status, "subject": subject(a.subject) if a.subject else None, "lesson_number": a.lesson_number,
            "minutes_late": a.minutes_late, "sync": history})
    history.status, history.finished_at = SchoolSyncHistory.Status.SUCCESS, timezone.now()
    history.save()
    return history
