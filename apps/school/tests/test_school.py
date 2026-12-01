from datetime import date, time, timedelta
from decimal import Decimal
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import make_user
from apps.notifications.models import Notification
from apps.school import models as m
from apps.school import services as S
from apps.school.integrations import crypto, edonish
from apps.school.integrations.base import OfficialSchoolClient, RemoteGrade, StudentInfo, SyncPayload, TokenSet


def school_fixture():
    school = m.School.objects.create(name="Test School", language="ru")
    algebra = m.SchoolSubject.objects.create(school=school, name="Алгебра", code="algebra")
    physics = m.SchoolSubject.objects.create(school=school, name="Физика", code="physics")
    cls_a = m.SchoolClass.objects.create(school=school, grade=9, letter="А", language="ru")
    cls_b = m.SchoolClass.objects.create(school=school, grade=9, letter="Б", language="ru")
    tuser = make_user("st_teacher", role="school_teacher")
    teacher = m.SchoolTeacher.objects.create(school=school, full_name="Teacher T", user=tuser)
    m.ClassSubject.objects.create(school_class=cls_a, subject=algebra, teacher=teacher)
    m.ClassSubject.objects.create(school_class=cls_a, subject=physics)
    m.ClassSubject.objects.create(school_class=cls_b, subject=algebra)
    s1, s2 = make_user("pupil1"), make_user("pupil2")
    m.SchoolStudentProfile.objects.create(user=s1, school=school, school_class=cls_a, confirmed_by_student=True)
    m.SchoolStudentProfile.objects.create(user=s2, school=school, school_class=cls_b, confirmed_by_student=True)
    return school, algebra, physics, cls_a, cls_b, tuser, teacher, s1, s2


class IsolationTests(TestCase):
    def setUp(self):
        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()
        self.hw_a = m.SchoolHomework.objects.create(school_class=self.a, subject=self.algebra, title="HW A", due_date=timezone.localdate() + timedelta(days=2))
        self.hw_private = m.SchoolHomework.objects.create(owner=self.s2, subject=self.algebra, title="Private", due_date=timezone.localdate(), source="manual")
        m.SchoolGrade.objects.create(student=self.s1, subject=self.algebra, value=5)
        m.SchoolGrade.objects.create(student=self.s2, subject=self.algebra, value=2)

    def test_student_sees_only_own_class_and_private(self):
        self.client.force_login(self.s1)
        self.assertEqual(self.client.get(self.hw_a.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(self.hw_private.get_absolute_url()).status_code, 404)
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(self.hw_a.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.hw_private.get_absolute_url()).status_code, 200)

    def test_grades_are_private(self):
        self.assertEqual(list(S.student_grades(self.s1).values_list("value", flat=True)), [Decimal("5.0")])
        self.client.force_login(self.s1)
        html = self.client.get(reverse("school:grades")).content.decode()
        self.assertNotIn(">2<", html)

    def test_manual_grade_labelled_and_deletable_only_by_owner(self):
        self.client.force_login(self.s1)
        self.client.post(reverse("school:grades"), {"subject": self.algebra.pk, "value": "4", "scale_max": 5, "date": "2026-11-20", "kind": "lesson"})
        g = m.SchoolGrade.objects.get(owner=self.s1)
        self.assertEqual(g.source, "manual")
        self.client.force_login(self.s2)
        self.client.post(reverse("school:grade_delete", args=[g.pk]))
        self.assertTrue(m.SchoolGrade.objects.filter(pk=g.pk).exists())

    def test_progress_tracking(self):
        self.client.force_login(self.s1)
        self.client.post(self.hw_a.get_absolute_url(), {"status": "completed", "note": "done"})
        self.assertEqual(m.HomeworkProgress.objects.get(student=self.s1).status, "completed")
        self.assertEqual(S.open_homework_count(self.s1), 0)

    def test_setup_required(self):
        u = make_user("newpupil")
        self.client.force_login(u)
        self.assertRedirects(self.client.get(reverse("school:grades")), reverse("school:setup"), fetch_redirect_response=False)
        r = self.client.post(reverse("school:setup"), {"school_class": self.a.pk, "confirm": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(u.school_profile.school_class, self.a)


class TeacherTests(TestCase):
    def setUp(self):
        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()

    def test_journal_scope_and_notification(self):
        self.client.force_login(self.tuser)
        url = reverse("school:journal")
        self.assertEqual(self.client.get(f"{url}?pair={self.a.pk}:{self.algebra.pk}").status_code, 200)
        self.assertEqual(self.client.get(f"{url}?pair={self.a.pk}:{self.physics.pk}").status_code, 403)  # not their subject
        self.assertEqual(self.client.get(f"{url}?pair={self.b.pk}:{self.algebra.pk}").status_code, 403)  # not their class
        self.client.post(url, {"pair": f"{self.a.pk}:{self.algebra.pk}", "student": self.s1.pk, "value": "5", "kind": "lesson"})
        self.assertTrue(m.SchoolGrade.objects.filter(student=self.s1, source="school", teacher=self.teacher).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.s1, kind="grade").exists())
        r = self.client.post(url, {"pair": f"{self.a.pk}:{self.algebra.pk}", "student": self.s2.pk, "value": "5"})
        self.assertEqual(r.status_code, 404)  # student of another class

    def test_homework_for_class_notifies(self):
        self.client.force_login(self.tuser)
        self.client.post(reverse("school:homework_create"), {"pair": f"{self.a.pk}:{self.algebra.pk}", "title": "№1", "issue_date": "2026-11-20", "due_date": "2026-11-25"})
        hw = m.SchoolHomework.objects.get(title="№1")
        self.assertEqual((hw.school_class, hw.source), (self.a, "school"))
        self.assertTrue(Notification.objects.filter(recipient=self.s1, kind="assignment").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.s2, kind="assignment").exists())

    def test_attendance_take(self):
        self.client.force_login(self.tuser)
        self.client.post(reverse("school:attendance_take"), {"pair": f"{self.a.pk}:{self.algebra.pk}", "date": "2026-11-20", "lesson": "2", f"s{self.s1.pk}": "absent"})
        self.assertEqual(m.SchoolAttendance.objects.get(student=self.s1).status, "absent")

    def test_instructor_without_school_role_has_no_access(self):
        self.client.force_login(make_user("instr", role="teacher"))
        self.assertEqual(self.client.get(reverse("school:journal")).status_code, 403)

    def test_messaging_school_teacher_to_own_students(self):
        from apps.notifications.services import can_message

        self.assertTrue(can_message(self.tuser, self.s1))
        self.assertFalse(can_message(self.tuser, self.s2))


class ImportTests(TestCase):
    def setUp(self):
        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()

    def test_student_import_is_private_and_labelled(self):
        self.client.force_login(self.s1)
        csv_data = "date;subject;value;kind\n2026-11-10;Алгебра;5;lesson\n2026-11-11;Химия;4;test\nbad;Алгебра;9;lesson\n".encode()
        r = self.client.post(reverse("school:edonish_action", args=["import"]), {"dataset": "grades", "confirm": "on", "file": SimpleUploadedFile("g.csv", csv_data)})
        self.assertEqual(r.status_code, 302)
        grades = m.SchoolGrade.objects.filter(student=self.s1, source="import")
        self.assertEqual(grades.count(), 2)
        self.assertTrue(all(g.owner == self.s1 for g in grades))
        h = m.SchoolSyncHistory.objects.get(user=self.s1)
        self.assertEqual((h.created, h.skipped, h.status), (2, 1, "partial"))
        # idempotent re-import
        self.client.post(reverse("school:edonish_action", args=["import"]), {"dataset": "grades", "confirm": "on", "file": SimpleUploadedFile("g.csv", csv_data)})
        self.assertEqual(m.SchoolGrade.objects.filter(student=self.s1, source="import").count(), 2)
        self.client.post(reverse("school:edonish_action", args=["purge"]))
        self.assertEqual(m.SchoolGrade.objects.filter(student=self.s1, source="import").count(), 0)

    def test_missing_columns(self):
        self.client.force_login(self.s1)
        self.client.post(reverse("school:edonish_action", args=["import"]), {"dataset": "timetable", "confirm": "on", "file": SimpleUploadedFile("t.csv", b"a,b\n1,2\n")})
        self.assertFalse(m.TimetableEntry.objects.exists())

    def test_admin_class_import(self):
        admin = make_user("adm", role="admin")
        self.client.force_login(admin)
        data = "weekday,lesson_number,start_time,end_time,subject,room\nПн,1,08:00,08:45,Алгебра,214\n2,1,08:00,08:45,Физика,\n".encode()
        self.client.post(reverse("school:admin_import"), {"dataset": "timetable", "school_class": self.a.pk, "confirm": "on", "file": SimpleUploadedFile("t.csv", data)})
        self.assertEqual(m.TimetableEntry.objects.filter(school_class=self.a, owner__isnull=True, source="import").count(), 2)
        self.assertEqual(len(S.lessons_for_day(self.s1, date(2026, 11, 30), None)), 1)  # Monday

    def test_template_download(self):
        self.client.force_login(self.s1)
        r = self.client.get(reverse("school:import_template", args=["grades"]))
        self.assertIn(b"date,subject,value", r.content)


class FakeClient(OfficialSchoolClient):
    def fetch(self, tokens):
        assert tokens.access_token == "tok-123"
        return SyncPayload(student=StudentInfo("42", "Official School", "9А"),
                           grades=[RemoteGrade("g1", "Алгебра", 5, date(2026, 11, 20))])


class EdonishTests(TestCase):
    def setUp(self):
        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()

    def test_no_official_api_switches_to_file_import(self):
        self.client.force_login(self.s1)
        self.client.post(reverse("school:edonish_action", args=["connect"]))
        integ = m.SchoolIntegration.objects.get(user=self.s1)
        self.assertEqual((integ.status, integ.mode), ("file_import", "file_import"))
        self.client.post(reverse("school:edonish_action", args=["sync"]))  # must not pretend to sync
        self.assertFalse(m.SchoolSyncHistory.objects.filter(mode="official_api").exists())

    def test_crypto_roundtrip(self):
        token = crypto.encrypt("secret")
        self.assertNotIn(b"secret", token)
        self.assertEqual(crypto.decrypt(token), "secret")

    @override_settings(EDONISH_OFFICIAL_CLIENT="apps.school.tests.test_school.FakeClient")
    def test_official_client_sync(self):
        integ = edonish.integration_for(self.s1)
        edonish.store_tokens(integ, TokenSet("tok-123"))
        h = edonish.sync_now(integ)
        self.assertEqual(h.status, "success")
        g = m.SchoolGrade.objects.get(student=self.s1, source="edonish")
        self.assertEqual(g.external_id, "g1")
        edonish.sync_now(integ)  # idempotent
        self.assertEqual(m.SchoolGrade.objects.filter(source="edonish").count(), 1)
        edonish.disconnect(integ)
        integ.refresh_from_db()
        self.assertIsNone(integ.access_token_enc)

    def test_admin_integrations_page_has_no_tokens(self):
        integ = edonish.integration_for(self.s1)
        integ.access_token_enc = crypto.encrypt("very-secret-token")
        integ.save()
        self.client.force_login(make_user("adm2", role="admin"))
        html = self.client.get(reverse("school:admin_integrations")).content.decode()
        self.assertNotIn("very-secret-token", html)


class LibraryTests(TestCase):
    def setUp(self):
        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()
        pdf = ContentFile(b"%PDF-1.4\n%demo", name="t.pdf")
        self.verified = m.SchoolTextbook.objects.create(title="Algebra 9", subject_code="algebra", subject_name="Алгебра", grade=9, language="ru",
                                                        source_name="Ministry", verification="verified", pdf=pdf)
        self.unverified = m.SchoolTextbook.objects.create(title="Unknown", subject_code="algebra", subject_name="Алгебра", grade=9, language="ru",
                                                          source_name="?", verification="unverified")
        self.other_lang = m.SchoolTextbook.objects.create(title="Алгебра (тадж.)", subject_code="algebra", subject_name="Алгебра", grade=9, language="tg",
                                                          source_name="Ministry", verification="verified")

    def test_matching_uses_only_verified_and_matching_language(self):
        result = dict((s.code, [t for t, _r, _e in items]) for s, items in S.match_textbooks(self.s1.school_profile))
        self.assertEqual(result["algebra"], [self.verified])
        self.assertEqual(result["physics"], [])

    def test_class_link_is_stronger_evidence(self):
        m.ClassTextbook.objects.create(school_class=self.a, subject=self.algebra, textbook=self.verified, evidence="school list")
        reasons = [r for s, items in S.match_textbooks(self.s1.school_profile) for _t, r, _e in items]
        self.assertEqual(reasons, ["class"])

    def test_reader_access(self):
        self.client.force_login(self.s1)
        self.assertEqual(self.client.get(reverse("reader:file", args=["textbook", self.verified.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("reader:read", args=["textbook", self.unverified.pk])).status_code, 404)

    def test_reader_state_is_per_user(self):
        import json

        self.client.force_login(self.s1)
        base = f"/reader/textbook/{self.verified.pk}/"
        self.client.post(base + "progress/", json.dumps({"page": 3, "total": 10}), content_type="application/json")
        b = self.client.post(base + "bookmark/", json.dumps({"page": 3}), content_type="application/json").json()
        self.client.post(base + "note/", json.dumps({"page": 3, "text": "важно"}), content_type="application/json")
        self.client.post(base + "favorite/", "{}", content_type="application/json")
        st = self.client.get(base + "state/").json()
        self.assertEqual((st["progress"]["page"], len(st["bookmarks"]), len(st["notes"]), st["favorite"]), (3, 1, 1, True))
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(base + "state/").json()["bookmarks"], [])
        r = self.client.post(base + "delete-bookmark/", json.dumps({"id": b["id"]}), content_type="application/json").json()
        self.assertFalse(r["deleted"])

    def test_admin_verification_requires_source(self):
        self.client.force_login(make_user("adm3", role="admin"))
        tb = m.SchoolTextbook.objects.create(title="No source", subject_code="x", subject_name="X", grade=5, language="ru", source_name="")
        self.client.post(reverse("school:admin_textbooks"), {"textbook": tb.pk, "decision": "verified"})
        tb.refresh_from_db()
        self.assertEqual(tb.verification, "unverified")

    def test_admin_crud_forbidden_for_others(self):
        self.client.force_login(self.s1)
        self.assertEqual(self.client.get(reverse("school:admin_list", args=["schools"])).status_code, 403)
        self.client.force_login(make_user("adm4", role="admin"))
        self.client.post(reverse("school:admin_create", args=["schools"]), {"name": "New School", "city": "Худжанд", "language": "tg", "is_active": "on"})
        self.assertTrue(m.School.objects.filter(name="New School").exists())


class HubTests(TestCase):
    def test_hub_for_roles(self):
        school_fixture()
        from apps.accounts.models import User

        for username in ("pupil1", "st_teacher"):
            self.client.force_login(User.objects.get(username=username))
            r = self.client.get(reverse("core:hub"))
            self.assertContains(r, "SCHOOL")
            self.assertContains(r, "LEARNING")
        self.client.force_login(make_user("adm5", role="admin"))
        self.assertEqual(self.client.get(reverse("core:hub")).status_code, 200)

    def test_env_attribute(self):
        school_fixture()
        from apps.accounts.models import User

        self.client.force_login(User.objects.get(username="pupil1"))
        self.assertContains(self.client.get(reverse("school:overview")), 'data-env="school"')
        self.assertContains(self.client.get(reverse("courses:explore")), 'data-env="learning"')

    @mock.patch("apps.school.tasks.notify")
    def test_morning_digest(self, notify):
        _school, algebra, _p, a, _b, _t, _tt, s1, _s2 = school_fixture()
        today = timezone.localdate()
        if today.weekday() == 6:
            return
        m.TimetableEntry.objects.create(school_class=a, subject=algebra, weekday=today.weekday(), lesson_number=1, start_time=time(8), end_time=time(8, 45))
        from apps.school.tasks import notify_today_lessons

        self.assertEqual(notify_today_lessons(), 1)


class SubmitAndCheckTests(TestCase):
    def setUp(self):
        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()
        self.hw = m.SchoolHomework.objects.create(school_class=self.a, subject=self.algebra, teacher=self.teacher, kind="classwork",
                                                  title="Классная №3", due_date=timezone.localdate() + timedelta(days=1), source="school")

    def test_full_cycle(self):
        # student submits answer + file
        self.client.force_login(self.s1)
        r = self.client.post(self.hw.get_absolute_url(), {"status": "new", "answer": "x = 2", "note": "приватно", "submit_work": "1",
                                                          "work_file": SimpleUploadedFile("w.pdf", b"%PDF-1.4 work", content_type="application/pdf")})
        self.assertEqual(r.status_code, 302)
        p = m.HomeworkProgress.objects.get(student=self.s1)
        self.assertEqual(p.status, "completed")
        self.assertTrue(Notification.objects.filter(recipient=self.tuser, kind="assignment").exists())
        # kind filter
        self.assertContains(self.client.get(reverse("school:homework") + "?kind=classwork"), "Классная №3")
        self.assertNotContains(self.client.get(reverse("school:homework") + "?kind=homework"), "Классная №3")
        # teacher sees answer (not private note), downloads file, grades
        self.client.force_login(self.tuser)
        html = self.client.get(self.hw.get_absolute_url()).content.decode()
        self.assertIn("x = 2", html)
        self.assertNotIn("приватно", html)
        f = self.client.get(reverse("school:homework_file", args=[self.hw.pk, "work"]) + f"?student={self.s1.pk}")
        self.assertEqual(f.status_code, 200)
        self.client.post(self.hw.get_absolute_url(), {"student": self.s1.pk, "value": "5", "comment": "Отлично"})
        p.refresh_from_db()
        self.assertEqual((int(p.grade.value), p.teacher_comment, p.grade.teacher), (5, "Отлично", self.teacher))
        self.assertTrue(Notification.objects.filter(recipient=self.s1, kind="grade").exists())
        # re-grade updates the same grade
        self.client.post(self.hw.get_absolute_url(), {"student": self.s1.pk, "value": "4", "comment": ""})
        self.assertEqual(m.SchoolGrade.objects.filter(student=self.s1).count(), 1)
        # cannot grade student of another class
        self.client.post(self.hw.get_absolute_url(), {"student": self.s2.pk, "value": "5"})
        self.assertFalse(m.SchoolGrade.objects.filter(student=self.s2).exists())
        # student sees the result
        self.client.force_login(self.s1)
        self.assertContains(self.client.get(self.hw.get_absolute_url()), "Проверено учителем")

    def test_other_student_cannot_download_work(self):
        m.HomeworkProgress.objects.create(homework=self.hw, student=self.s1, status="completed",
                                          work_file=SimpleUploadedFile("w.pdf", b"%PDF-1.4"))
        self.client.force_login(self.s2)
        r = self.client.get(reverse("school:homework_file", args=[self.hw.pk, "work"]) + f"?student={self.s1.pk}")
        self.assertEqual(r.status_code, 404)
