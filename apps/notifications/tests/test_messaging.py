from django.test import TestCase
from django.urls import reverse

from apps.core.testing import enroll, make_course, make_user
from apps.notifications.models import Message, Notification
from apps.notifications.services import can_message


class MessagingTests(TestCase):
    def setUp(self):
        self.t = make_user("t", role="teacher")
        self.s1, self.s2 = make_user("s1"), make_user("s2")
        self.c = make_course(self.t)
        enroll(self.c, self.s1)

    def test_policy(self):
        self.assertTrue(can_message(self.s1, self.t))
        self.assertTrue(can_message(self.t, self.s1))
        self.assertFalse(can_message(self.s2, self.t))
        self.assertFalse(can_message(self.s1, self.s2))

    def test_send_creates_notification(self):
        self.client.force_login(self.s1)
        self.client.post(reverse("notifications:conversation", args=[self.t.pk]), {"body": "Hello"})
        self.assertTrue(Message.objects.filter(sender=self.s1, recipient=self.t).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.t, kind="message").exists())

    def test_forbidden_conversation(self):
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(reverse("notifications:conversation", args=[self.s1.pk])).status_code, 403)

    def test_notifications_are_private(self):
        n = Notification.objects.create(recipient=self.s1, title="x")
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(reverse("notifications:open", args=[n.pk])).status_code, 404)
