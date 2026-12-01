from datetime import timedelta
from unittest import mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.assessments import services
from apps.assessments.models import Answer, Assignment, Exam, ExamAttempt, Grade, Question
from apps.core.testing import enroll, make_course, make_user
from apps.courses.models import StudyGroup


class AssignmentTests(TestCase):
    def setUp(self):
        self.teacher = make_user("t", role="teacher")
        self.s1, self.s2 = make_user("s1"), make_user("s2")
        self.course = make_course(self.teacher)
        enroll(self.course, self.s1)
        enroll(self.course, self.s2)
        self.a = Assignment.objects.create(course=self.course, title="HW", description="do", due_date=timezone.now() + timedelta(days=1), max_score=10)

    def test_submit_and_grade(self):
        sub = services.submit_assignment(self.a, self.s1, "answer")
        services.grade_submission(sub, self.teacher, 8, "good")
        g = Grade.objects.get(submission=sub)
        self.assertEqual((g.score, g.max_score), (8, 10))
        with self.assertRaises(ValidationError):
            services.submit_assignment(self.a, self.s1, "again")

    def test_score_bounds_and_permissions(self):
        sub = services.submit_assignment(self.a, self.s1, "answer")
        with self.assertRaises(ValidationError):
            services.grade_submission(sub, self.teacher, 11, "")
        with self.assertRaises(PermissionDenied):
            services.grade_submission(sub, make_user("t2", role="teacher"), 5, "")

    def test_group_assignment_visibility(self):
        g = StudyGroup.objects.create(course=self.course, name="A")
        self.course.enrollments.filter(student=self.s1).update(group=g)
        self.a.groups.add(g)
        self.assertTrue(self.a.is_assigned_to(self.s1))
        self.assertFalse(self.a.is_assigned_to(self.s2))
        with self.assertRaises(PermissionDenied):
            services.submit_assignment(self.a, self.s2, "x")

    def test_late_policy(self):
        self.a.due_date = timezone.now() - timedelta(hours=1)
        self.a.allow_late = False
        self.a.save()
        with self.assertRaises(ValidationError):
            services.submit_assignment(self.a, self.s1, "late")
        self.a.allow_late = True
        self.a.save()
        self.assertTrue(services.submit_assignment(self.a, self.s1, "late").is_late)

    def test_students_cannot_access_others_work(self):
        f = SimpleUploadedFile("work.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        sub = services.submit_assignment(self.a, self.s1, "mine", f)
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(reverse("assessments:submission_file", args=[sub.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("assessments:submission_grade", args=[sub.pk])).status_code, 403)
        self.client.force_login(self.s1)
        self.assertEqual(self.client.get(reverse("assessments:submission_file", args=[sub.pk])).status_code, 200)

    def test_disguised_executable_rejected(self):
        bad = SimpleUploadedFile("evil.pdf", b"MZ\x90\x00 not a pdf", content_type="application/pdf")
        with self.assertRaises(ValidationError):
            services.submit_assignment(self.a, self.s1, "x", bad)


class ExamTests(TestCase):
    def setUp(self):
        self.teacher = make_user("t", role="teacher")
        self.s = make_user("s")
        self.course = make_course(self.teacher)
        enroll(self.course, self.s)
        self.exam = Exam.objects.create(course=self.course, title="Quiz", time_limit_minutes=10, is_published=True,
                                        available_from=timezone.now() - timedelta(minutes=1), max_attempts=1)
        self.q1 = Question.objects.create(exam=self.exam, text="2+2", kind="single", points=1)
        self.right = Answer.objects.create(question=self.q1, text="4", is_correct=True)
        self.wrong = Answer.objects.create(question=self.q1, text="5")
        self.q2 = Question.objects.create(exam=self.exam, text="pick", kind="multiple", points=2)
        self.m1 = Answer.objects.create(question=self.q2, text="a", is_correct=True)
        self.m2 = Answer.objects.create(question=self.q2, text="b", is_correct=True)
        Answer.objects.create(question=self.q2, text="c")
        self.q3 = Question.objects.create(exam=self.exam, text="capital of France", kind="text", points=1, reference_answer="Paris")

    def test_autograde(self):
        att = services.start_attempt(self.exam, self.s)
        services.save_answer(att, self.q1, [self.right.pk])
        services.save_answer(att, self.q2, [self.m1.pk])  # partial = wrong
        services.save_answer(att, self.q3, text=" paris. ")
        att = services.finish_attempt(att)
        self.assertEqual(att.status, "graded")
        self.assertEqual(float(att.score), 2.0)
        self.assertEqual(float(att.max_score), 4.0)
        self.assertTrue(Grade.objects.filter(attempt=att).exists())

    def test_attempt_limit(self):
        services.finish_attempt(services.start_attempt(self.exam, self.s))
        with self.assertRaises(ValidationError):
            services.start_attempt(self.exam, self.s)

    def test_manual_review_for_free_text(self):
        self.q3.reference_answer = ""
        self.q3.save()
        att = services.finish_attempt(services.start_attempt(self.exam, self.s))
        self.assertEqual(att.status, "submitted")
        ans = att.answers.get(question=self.q3)
        services.review_attempt(att, self.teacher, {ans.pk: 1})
        att.refresh_from_db()
        self.assertEqual(att.status, "graded")

    def test_timer_enforced_on_server(self):
        att = services.start_attempt(self.exam, self.s)
        ExamAttempt.objects.filter(pk=att.pk).update(started_at=timezone.now() - timedelta(minutes=20))
        att.refresh_from_db()
        with self.assertRaises(ValidationError):
            services.save_answer(att, self.q1, [self.right.pk])
        att.refresh_from_db()
        self.assertTrue(att.auto_submitted)
        self.assertNotEqual(att.status, "in_progress")

    def test_unenrolled_student_cannot_start(self):
        with self.assertRaises(PermissionDenied):
            services.start_attempt(self.exam, make_user("x"))

    def test_take_view_hides_other_students_attempt(self):
        att = services.start_attempt(self.exam, self.s)
        other = make_user("o")
        enroll(self.course, other)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("assessments:attempt_take", args=[att.pk])).status_code, 403)

    @mock.patch("apps.assessments.services.notify")
    def test_save_endpoint(self, _n):
        att = services.start_attempt(self.exam, self.s)
        self.client.force_login(self.s)
        r = self.client.post(reverse("assessments:attempt_save", args=[att.pk]), {"question": self.q1.pk, "options": [self.right.pk]},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(list(att.answers.get(question=self.q1).selected.all()), [self.right])
