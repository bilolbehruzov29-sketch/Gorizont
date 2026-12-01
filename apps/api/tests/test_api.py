from django.test import TestCase

from apps.core.testing import enroll, make_course, make_user


class APITests(TestCase):
    def setUp(self):
        self.admin = make_user("a", role="admin")
        self.t = make_user("t", role="teacher")
        self.s = make_user("s")
        self.c = make_course(self.t)

    def test_auth_required(self):
        self.assertIn(self.client.get("/api/v1/courses/").status_code, (401, 403))

    def test_users_admin_only(self):
        self.client.force_login(self.s)
        self.assertEqual(self.client.get("/api/v1/users/").status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/api/v1/users/").status_code, 200)

    def test_enroll_and_lessons(self):
        self.client.force_login(self.s)
        self.assertEqual(self.client.get(f"/api/v1/courses/{self.c.slug}/lessons/").status_code, 403)
        r = self.client.post(f"/api/v1/courses/{self.c.slug}/enroll/")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(self.client.get(f"/api/v1/courses/{self.c.slug}/lessons/").json()), 2)

    def test_grades_scoped(self):
        from apps.assessments.models import Grade

        other = make_user("o")
        enroll(self.c, self.s)
        enroll(self.c, other)
        Grade.objects.create(student=other, course=self.c, title="x", score=1, max_score=2)
        self.client.force_login(self.s)
        self.assertEqual(self.client.get("/api/v1/grades/").json()["count"], 0)
        self.client.force_login(self.t)
        self.assertEqual(self.client.get("/api/v1/grades/").json()["count"], 1)

    def test_student_cannot_edit_course(self):
        self.client.force_login(self.s)
        r = self.client.patch(f"/api/v1/courses/{self.c.slug}/", {"title": "hacked"}, content_type="application/json")
        self.assertEqual(r.status_code, 403)
