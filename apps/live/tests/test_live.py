from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase
from django.urls import reverse

from apps.core.testing import enroll, make_course, make_user, soon
from apps.courses.models import StudyGroup
from apps.live.models import LiveClass, LiveClassParticipant
from apps.live.routing import websocket_urlpatterns

app = URLRouter(websocket_urlpatterns)


class AuthScope:
    """Inject an authenticated user into the websocket scope."""

    def __init__(self, inner, user):
        self.inner, self.user = inner, user

    async def __call__(self, scope, receive, send):
        return await self.inner({**scope, "user": self.user}, receive, send)


class LiveClassTests(TransactionTestCase):
    def setUp(self):
        self.t = make_user("t", role="teacher")
        self.s1, self.s2, self.outsider = make_user("s1"), make_user("s2"), make_user("out")
        self.c = make_course(self.t)
        self.g = StudyGroup.objects.create(course=self.c, name="A")
        enroll(self.c, self.s1, group=self.g)
        enroll(self.c, self.s2)
        self.lc = LiveClass.objects.create(course=self.c, teacher=self.t, title="Live", scheduled_start=soon(), status="live")

    def test_can_join_rules(self):
        self.assertTrue(self.lc.can_join(self.t))
        self.assertTrue(self.lc.can_join(self.s1))
        self.assertFalse(self.lc.can_join(self.outsider))
        self.lc.group = self.g
        self.lc.save()
        self.assertFalse(self.lc.can_join(self.s2))
        self.lc.status = "ended"
        self.lc.save()
        self.assertFalse(self.lc.can_join(self.s1))

    def test_room_view_permissions(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("live:room", args=[self.lc.pk])).status_code, 403)
        self.client.force_login(self.s1)
        self.assertEqual(self.client.get(reverse("live:room", args=[self.lc.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("live:start", args=[self.lc.pk])).status_code, 403)

    async def _connect(self, user):
        comm = WebsocketCommunicator(AuthScope(app, user), f"/ws/live/{self.lc.pk}/")
        connected, code = await comm.connect()
        return comm, connected, code

    async def test_websocket_flow(self):
        out, ok, code = await self._connect(self.outsider)
        self.assertFalse(ok)
        host, ok, _ = await self._connect(self.t)
        self.assertTrue(ok)
        welcome = await host.receive_json_from()
        self.assertEqual(welcome["type"], "welcome")
        self.assertTrue(welcome["is_host"])
        await host.receive_json_from()  # participants
        stu, ok, _ = await self._connect(self.s1)
        self.assertTrue(ok)
        sw = await stu.receive_json_from()
        self.assertFalse(sw["is_host"])

        async def drain_until(comm, kind):
            for _ in range(10):
                m = await comm.receive_json_from(timeout=2)
                if m["type"] == kind:
                    return m
            raise AssertionError(kind)

        # mesh join + targeted signaling
        await stu.send_json_to({"type": "ready", "media": {"audio": True}})
        joined = await drain_until(host, "peer_joined")
        self.assertEqual(joined["peer"], sw["peer"])
        await host.send_json_to({"type": "ready"})
        await host.send_json_to({"type": "signal", "to": sw["peer"], "data": {"sdp": {"type": "offer", "sdp": "x"}}})
        sig = await drain_until(stu, "signal")
        self.assertEqual(sig["from"], welcome["peer"])
        # chat is persisted and broadcast
        await stu.send_json_to({"type": "chat", "text": "Hello!"})
        msg = await drain_until(host, "chat")
        self.assertEqual(msg["message"]["text"], "Hello!")
        # students cannot use host actions or draw by default
        await stu.send_json_to({"type": "host", "action": "remove", "user_id": self.t.pk})
        err = await drain_until(stu, "error")
        self.assertEqual(err["error"], "host_only")
        await stu.send_json_to({"type": "wb", "op": {"kind": "clear"}})
        self.assertEqual((await drain_until(stu, "error"))["error"], "whiteboard_forbidden")
        # host removes the student -> socket closed and cannot rejoin
        await host.send_json_to({"type": "host", "action": "remove", "user_id": self.s1.pk})
        removed = await drain_until(stu, "host_action")
        self.assertEqual(removed["action"], "removed")
        await stu.disconnect()
        again, ok, _ = await self._connect(self.s1)
        self.assertFalse(ok)
        await host.disconnect()
        p = await database_sync_to_async(LiveClassParticipant.objects.get)(live_class=self.lc, user=self.s1)
        self.assertTrue(p.is_removed)

    async def test_recording_requires_consent(self):
        await database_sync_to_async(LiveClass.objects.filter(pk=self.lc.pk).update)(recording_allowed=True)
        host, _ok, _ = await self._connect(self.t)
        stu, _ok, _ = await self._connect(self.s1)
        await host.send_json_to({"type": "host", "action": "request_consent"})
        await host.send_json_to({"type": "host", "action": "recording", "value": True})
        for _ in range(10):
            m = await host.receive_json_from(timeout=2)
            if m["type"] == "error":
                self.assertEqual(m["error"], "consent_missing")
                break
        else:
            self.fail("recording started without consent")
        await stu.send_json_to({"type": "consent", "value": True})
        await stu.receive_json_from(timeout=2)
        await host.send_json_to({"type": "host", "action": "recording", "value": True})
        for _ in range(10):
            m = await host.receive_json_from(timeout=2)
            if m["type"] == "recording_state":
                self.assertTrue(m["value"])
                break
        else:
            self.fail("recording not started")
        await host.disconnect()
        await stu.disconnect()

    def test_reschedule_notifies(self):
        from apps.notifications.models import Notification

        lc = LiveClass.objects.create(course=self.c, teacher=self.t, title="Later", scheduled_start=soon(120))
        self.client.force_login(self.t)
        new_time = (lc.scheduled_start + __import__("datetime").timedelta(days=1)).astimezone().strftime("%Y-%m-%dT%H:%M")
        r = self.client.post(reverse("live:edit", args=[lc.pk]), {"course": self.c.pk, "title": "Later", "scheduled_start": new_time, "duration_minutes": 60})
        self.assertEqual(r.status_code, 302)
        lc.refresh_from_db()
        self.assertIsNotNone(lc.rescheduled_from)
        self.assertTrue(Notification.objects.filter(recipient=self.s1, kind="class_rescheduled").exists())

    def test_reminder_task(self):
        from apps.live.tasks import send_upcoming_class_reminders
        from apps.notifications.models import Notification

        LiveClass.objects.create(course=self.c, teacher=self.t, title="Soon", scheduled_start=soon(20))
        self.assertEqual(send_upcoming_class_reminders(), 1)
        self.assertTrue(Notification.objects.filter(recipient=self.s2, kind="class_upcoming").exists())
        self.assertEqual(send_upcoming_class_reminders(), 0)
