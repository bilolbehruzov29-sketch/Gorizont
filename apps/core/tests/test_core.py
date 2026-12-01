from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.core.testing import enroll, make_course, make_user
from apps.core.validators import validate_document_file, validate_image_file


class ValidatorTests(TestCase):
    def test_rejects(self):
        for name, data in (("a.exe", b"MZ.."), ("a.pdf", b"not a pdf"), ("a.svg", b"<svg/>"), ("a.docx", b"MZ")):
            with self.assertRaises(ValidationError, msg=name):
                validate_document_file(SimpleUploadedFile(name, data))
        with self.assertRaises(ValidationError):
            validate_image_file(SimpleUploadedFile("x.png", b"GIF89a"))

    def test_accepts(self):
        validate_document_file(SimpleUploadedFile("a.pdf", b"%PDF-1.7"))
        validate_document_file(SimpleUploadedFile("a.txt", b"hello"))


class MediaAndPagesTests(TestCase):
    def test_private_media_not_served(self):
        u = make_user("s")
        self.client.force_login(u)
        self.assertEqual(self.client.get("/media/private/submissions/1/x.pdf").status_code, 404)
        self.assertEqual(self.client.get("/media/public/../private/x").status_code, 404)

    def test_dashboards_per_role(self):
        t = make_user("t", role="teacher")
        s = make_user("s")
        a = make_user("a", role="admin")
        c = make_course(t)
        enroll(c, s)
        for user, marker in ((a, "Обзор платформы"), (t, "Мои курсы"), (s, "С возвращением")):
            self.client.force_login(user)
            self.assertContains(self.client.get("/dashboard/"), marker)

    def test_search_respects_access(self):
        t = make_user("t", role="teacher")
        s = make_user("s")
        c = make_course(t, title="Secret algebra")
        c.lessons.update(title="Hidden lesson zz")
        self.client.force_login(s)
        r = self.client.get("/search/?q=zz")
        self.assertNotContains(r, "Hidden lesson zz")
        enroll(c, s)
        self.assertContains(self.client.get("/search/?q=zz"), "Hidden lesson zz")

    def test_schedule_events(self):
        from apps.core.testing import soon
        from apps.live.models import LiveClass

        t = make_user("t", role="teacher")
        s, o = make_user("s"), make_user("o")
        c = make_course(t)
        enroll(c, s)
        LiveClass.objects.create(course=c, teacher=t, title="Lesson", scheduled_start=soon())
        self.client.force_login(s)
        self.assertEqual(len(self.client.get("/schedule/events/").json()), 1)
        self.client.force_login(o)
        self.assertEqual(len(self.client.get("/schedule/events/").json()), 0)
