from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.core.models import PlatformSettings
from apps.core.testing import enroll, make_course, make_user
from apps.courses import services
from apps.courses.models import CourseEnrollment
from apps.notifications.models import Notification


class EnrollmentTests(TestCase):
    def setUp(self):
        self.teacher = make_user("t", role="teacher")
        self.other_teacher = make_user("t2", role="teacher")
        self.student = make_user("s")
        self.course = make_course(self.teacher)

    def test_auto_enrollment(self):
        e = services.request_enrollment(self.course, self.student)
        self.assertEqual(e.status, "approved")
        self.assertTrue(Notification.objects.filter(recipient=self.student, kind="enrollment").exists())

    def test_approval_mode_follows_platform_setting(self):
        self.course.enrollment_mode = "platform"
        self.course.save()
        e = services.request_enrollment(self.course, self.student)
        self.assertEqual(e.status, "pending")
        services.decide_enrollment(e, self.teacher, approve=True)
        e.refresh_from_db()
        self.assertEqual(e.status, "approved")
        s = PlatformSettings.load()
        s.auto_approve_enrollments = True
        s.save()
        self.assertFalse(self.course.requires_approval())

    def test_other_teacher_cannot_approve(self):
        self.course.enrollment_mode = "approval"
        self.course.save()
        e = services.request_enrollment(self.course, self.student)
        with self.assertRaises(PermissionDenied):
            services.decide_enrollment(e, self.other_teacher, approve=True)

    def test_capacity_and_status(self):
        self.course.max_students = 1
        self.course.save()
        services.request_enrollment(self.course, self.student)
        with self.assertRaises(ValidationError):
            services.request_enrollment(self.course, make_user("s2"))
        self.course.max_students = 10
        self.course.status = "closed"
        self.course.save()
        with self.assertRaises(ValidationError):
            services.request_enrollment(self.course, make_user("s3"))

    def test_teacher_cannot_enroll_and_double_enroll_rejected(self):
        with self.assertRaises(PermissionDenied):
            services.request_enrollment(self.course, self.other_teacher)
        services.request_enrollment(self.course, self.student)
        with self.assertRaises(ValidationError):
            services.request_enrollment(self.course, self.student)

    def test_cancel_and_reenroll(self):
        e = services.request_enrollment(self.course, self.student)
        services.cancel_enrollment(e, self.student)
        self.assertEqual(CourseEnrollment.objects.get(pk=e.pk).status, "cancelled")
        self.assertEqual(services.request_enrollment(self.course, self.student).status, "approved")

    def test_enroll_view(self):
        self.client.force_login(self.student)
        self.client.post(reverse("courses:enroll", args=[self.course.slug]))
        self.assertTrue(self.course.is_enrolled(self.student))


class ContentAccessTests(TestCase):
    def setUp(self):
        self.teacher = make_user("t", role="teacher")
        self.student = make_user("s")
        self.course = make_course(self.teacher)
        self.lesson = self.course.lessons.first()

    def test_lesson_requires_enrollment(self):
        self.client.force_login(self.student)
        url = reverse("courses:lesson", args=[self.course.slug, self.lesson.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        enroll(self.course, self.student)
        self.assertContains(self.client.get(url), "Lesson one content")

    def test_progress_and_completion(self):
        enroll(self.course, self.student)
        self.client.force_login(self.student)
        self.client.post(reverse("courses:lesson_complete", args=[self.course.slug, self.lesson.pk]))
        e = CourseEnrollment.objects.get(course=self.course, student=self.student)
        self.assertEqual(e.progress_percent(), 50)

    def test_only_course_teacher_manages(self):
        other = make_user("t2", role="teacher")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("courses:edit", args=[self.course.slug])).status_code, 403)
        self.assertEqual(self.client.get(reverse("courses:manage_students", args=[self.course.slug])).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("courses:edit", args=[self.course.slug])).status_code, 200)

    def test_complete_course_issues_certificate(self):
        e = enroll(self.course, self.student)
        cert = services.complete_course(e, self.teacher)
        self.assertEqual(cert.student, self.student)
        self.assertEqual(self.client.get(cert.get_absolute_url()).status_code, 200)  # public verification

    def test_unpublished_course_hidden_from_students(self):
        self.course.is_published = False
        self.course.save()
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.course.get_absolute_url()).status_code, 404)


class PaidCourseTests(TestCase):
    def test_paid_course_requires_admin_confirmation(self):
        t, s, admin = make_user("pt", role="teacher"), make_user("ps"), make_user("pa", role="admin")
        c = make_course(t, price=150)
        e = services.request_enrollment(c, s)
        self.assertEqual((e.status, e.payment_status), ("pending", "pending"))
        services.decide_enrollment(e, admin, approve=True)
        e.refresh_from_db()
        self.assertEqual((e.status, e.payment_status), ("approved", "paid"))
