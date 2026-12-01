from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import AuditLog, User
from apps.core.models import PlatformSettings
from apps.core.testing import make_user


class AuthTests(TestCase):
    def test_registration_always_creates_student(self):
        r = self.client.post(reverse("accounts:register"), {
            "first_name": "A", "last_name": "B", "username": "newbie", "email": "n@x.io", "preferred_language": "ru",
            "password1": "Sup3rStrong!pw", "password2": "Sup3rStrong!pw", "role": "admin"})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username="newbie")
        self.assertEqual(u.role, "student")
        self.assertTrue(hasattr(u, "student_profile"))

    def test_registration_can_be_disabled(self):
        s = PlatformSettings.load()
        s.allow_self_registration = False
        s.save()
        self.assertEqual(self.client.get(reverse("accounts:register")).status_code, 403)

    def test_login_with_email_and_blocked_user_message(self):
        u = make_user("kid")
        r = self.client.post(reverse("accounts:login"), {"username": "kid@t.local", "password": "Passw0rd!x"})
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        u.is_active, u.blocked_reason = False, "spam"
        u.save()
        r = self.client.post(reverse("accounts:login"), {"username": "kid", "password": "Passw0rd!x"})
        self.assertContains(r, "заблокирован")

    def test_password_reset_sends_email(self):
        from django.core import mail

        make_user("kid")
        self.client.post(reverse("accounts:password_reset"), {"email": "kid@t.local"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/accounts/password/reset/", mail.outbox[0].body)


class AdminUserManagementTests(TestCase):
    def setUp(self):
        self.admin = make_user("boss", role="admin")
        self.teacher = make_user("t1", role="teacher")
        self.student = make_user("s1")

    def test_only_admin_can_manage_users(self):
        for u, code in ((self.teacher, 403), (self.student, 403), (self.admin, 200)):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("core:admin_users")).status_code, code)

    def test_admin_creates_teacher_and_action_is_logged(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("core:admin_user_create"), {
            "first_name": "T", "last_name": "N", "username": "newt", "email": "newt@x.io", "role": "teacher",
            "preferred_language": "ru", "is_active": "on", "password": "Sup3rStrong!pw"})
        self.assertEqual(r.status_code, 302)
        t = User.objects.get(username="newt")
        self.assertTrue(t.is_teacher and hasattr(t, "teacher_profile"))
        self.assertTrue(AuditLog.objects.filter(action="user.create", target_id=str(t.pk)).exists())

    def test_block_and_restore(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("core:admin_user_block", args=[self.student.pk]), {"reason": "x"})
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_active)
        self.assertTrue(AuditLog.objects.filter(action="user.block").exists())
        self.client.post(reverse("core:admin_user_block", args=[self.student.pk]))
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_active)

    def test_admin_cannot_block_self(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("core:admin_user_block", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)


class LockoutTests(TestCase):
    def test_lockout_after_failures(self):
        make_user("victim")
        for _ in range(5):
            self.client.post(reverse("accounts:login"), {"username": "victim", "password": "wrong-pass"})
        r = self.client.post(reverse("accounts:login"), {"username": "victim", "password": "Passw0rd!x"})
        self.assertContains(r, "Слишком много неудачных попыток")
        self.assertEqual(AuditLog.objects.filter(action="auth.login_failed").count(), 5)
