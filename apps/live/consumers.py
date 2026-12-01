"""WebRTC signaling + classroom realtime features over Django Channels.

Topology: full mesh between participants. The server never sees media; it relays
SDP/ICE between peers, enforces who may enter the room and which host-only actions
are allowed, persists chat, the whiteboard and attendance.
"""
import uuid

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.utils import timezone

from .models import LiveChatMessage, LiveClass, LiveClassParticipant

MAX_WB_OPS = 5000


def room_group(class_id):
    return f"live_{class_id}"


def user_group(class_id, user_id):
    return f"live_{class_id}_u_{user_id}"


class LiveClassConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.user = self.scope.get("user")
        self.class_id = int(self.scope["url_route"]["kwargs"]["pk"])
        if not self.user or not self.user.is_authenticated:
            await self.close(code=4401)
            return
        info = await self._load(self.class_id, self.user)
        if info is None:
            await self.close(code=4403)  # not a member / removed / class closed
            return
        self.is_host = info["is_host"]
        self.peer_id = uuid.uuid4().hex[:12]
        self.ready = False
        self.group = room_group(self.class_id)
        self.ugroup = user_group(self.class_id, self.user.pk)
        self.joined_at = timezone.now()
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.channel_layer.group_add(self.ugroup, self.channel_name)
        await self.accept()
        await self._mark_online(True)
        await self.send_json({
            "type": "welcome", "peer": self.peer_id, "user": self._me(), "is_host": self.is_host,
            "status": info["status"], "chat": info["chat"], "whiteboard": info["whiteboard"],
            "students_can_draw": info["students_can_draw"], "recording_allowed": info["recording_allowed"],
        })
        await self._broadcast_participants()

    async def disconnect(self, code):
        if not hasattr(self, "peer_id"):
            return
        await self.channel_layer.group_send(self.group, {"type": "relay", "payload": {"type": "peer_left", "peer": self.peer_id}, "exclude": self.channel_name})
        await self.channel_layer.group_discard(self.group, self.channel_name)
        await self.channel_layer.group_discard(self.ugroup, self.channel_name)
        await self._mark_online(False)
        await self._broadcast_participants()

    # ---------------- client → server ----------------
    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        handler = getattr(self, f"on_{kind}", None) if isinstance(kind, str) and kind.isidentifier() else None
        if handler is None:
            await self.send_json({"type": "error", "error": "unknown message"})
            return
        await handler(content)

    async def on_ready(self, content):
        """Client has local media and wants to join the mesh (only once the class is live)."""
        status = await self._status()
        if status != LiveClass.Status.LIVE and not self.is_host:
            await self.send_json({"type": "error", "error": "class_not_started"})
            return
        self.ready = True
        await self.channel_layer.group_send(self.group, {"type": "relay", "exclude": self.channel_name, "payload": {
            "type": "peer_joined", "peer": self.peer_id, "user": self._me(), "media": content.get("media", {})}})

    async def on_signal(self, content):
        """Relay SDP/ICE to one peer of THIS room only (addressed by peer id inside the room group)."""
        target = content.get("to")
        if not self.ready or not isinstance(target, str) or len(target) > 32:
            return
        await self.channel_layer.group_send(self.group, {"type": "relay", "only": target, "payload": {
            "type": "signal", "from": self.peer_id, "user": self._me(), "data": content.get("data"), "media": content.get("media", {})}})

    async def on_media(self, content):
        state = {k: bool(content.get(k)) for k in ("audio", "video", "screen", "hand")}
        await self.channel_layer.group_send(self.group, {"type": "relay", "exclude": self.channel_name,
                                                         "payload": {"type": "media", "peer": self.peer_id, "user_id": self.user.pk, "state": state}})

    async def on_chat(self, content):
        text = str(content.get("text", "")).strip()[:2000]
        if not text:
            return
        msg = await self._save_chat(text)
        await self.channel_layer.group_send(self.group, {"type": "relay", "payload": {"type": "chat", "message": msg}})

    async def on_wb(self, content):
        if not (self.is_host or await self._students_can_draw()):
            await self.send_json({"type": "error", "error": "whiteboard_forbidden"})
            return
        op = content.get("op") or {}
        if op.get("kind") not in ("stroke", "clear", "undo", "text"):
            return
        await self._save_wb(op)
        await self.channel_layer.group_send(self.group, {"type": "relay", "exclude": self.channel_name, "payload": {"type": "wb", "op": op}})

    async def on_wb_show(self, content):
        if self.is_host:
            await self.channel_layer.group_send(self.group, {"type": "relay", "exclude": self.channel_name,
                                                             "payload": {"type": "wb_show", "show": bool(content.get("show"))}})

    async def on_consent(self, content):
        await self._set_consent(bool(content.get("value")))
        await self._broadcast_participants()

    async def on_host(self, content):
        if not self.is_host:
            await self.send_json({"type": "error", "error": "host_only"})
            return
        action, target = content.get("action"), content.get("user_id")
        if action in ("mute", "stop_video") and target:
            await self.channel_layer.group_send(user_group(self.class_id, int(target)), {"type": "relay", "payload": {"type": "host_action", "action": action}})
        elif action == "remove" and target and int(target) != self.user.pk:
            await self._remove(int(target))
            await self.channel_layer.group_send(user_group(self.class_id, int(target)), {"type": "force_close"})
        elif action == "allow_draw":
            value = await self._toggle_draw(bool(content.get("value")))
            await self.channel_layer.group_send(self.group, {"type": "relay", "payload": {"type": "draw_permission", "value": value}})
        elif action == "request_consent":
            await self._reset_consent()
            await self.channel_layer.group_send(self.group, {"type": "relay", "exclude": self.channel_name, "payload": {"type": "consent_request"}})
            await self._broadcast_participants()
        elif action == "recording":
            on = bool(content.get("value"))
            if on and not await self._all_consented():
                await self.send_json({"type": "error", "error": "consent_missing"})
                return
            await self.channel_layer.group_send(self.group, {"type": "relay", "payload": {"type": "recording_state", "value": on}})
        await self._broadcast_participants()

    # ---------------- server → client ----------------
    async def relay(self, event):
        if event.get("exclude") == self.channel_name:
            return
        if event.get("only") and event["only"] != self.peer_id:
            return
        await self.send_json(event["payload"])

    async def force_close(self, event):
        await self.send_json({"type": "host_action", "action": "removed"})
        await self.close(code=4403)

    async def class_event(self, event):  # sent by HTTP views (start/end)
        await self.send_json(event["payload"])
        if event["payload"].get("type") == "class_ended" and not self.is_host:
            await self.close(code=4000)

    # ---------------- helpers ----------------
    def _me(self):
        u = self.user
        return {"id": u.pk, "name": u.display_name, "initials": u.initials, "role": u.role, "is_host": getattr(self, "is_host", False)}

    async def _broadcast_participants(self):
        data = await self._participants()
        await self.channel_layer.group_send(self.group, {"type": "relay", "payload": {"type": "participants", "items": data}})

    @database_sync_to_async
    def _load(self, pk, user):
        lc = LiveClass.objects.filter(pk=pk).select_related("course").first()
        if lc is None or not lc.can_join(user):
            return None
        chat = [self._chat_dict(m) for m in lc.chat_messages.select_related("user").order_by("-created_at")[:50]][::-1]
        return {"is_host": lc.can_host(user), "status": lc.status, "chat": chat, "whiteboard": lc.whiteboard[-MAX_WB_OPS:],
                "students_can_draw": lc.students_can_draw,
                "recording_allowed": lc.recording_allowed and self._platform_recording()}

    @staticmethod
    def _platform_recording():
        from apps.core.models import PlatformSettings

        return PlatformSettings.load().allow_class_recording

    @staticmethod
    def _chat_dict(m):
        return {"id": m.pk, "user": m.user.display_name, "user_id": m.user_id, "text": m.text, "time": timezone.localtime(m.created_at).strftime("%H:%M")}

    @database_sync_to_async
    def _status(self):
        return LiveClass.objects.filter(pk=self.class_id).values_list("status", flat=True).first()

    @database_sync_to_async
    def _students_can_draw(self):
        return LiveClass.objects.filter(pk=self.class_id, students_can_draw=True).exists()

    @database_sync_to_async
    def _toggle_draw(self, value):
        LiveClass.objects.filter(pk=self.class_id).update(students_can_draw=value)
        return value

    @database_sync_to_async
    def _mark_online(self, online):
        p, _ = LiveClassParticipant.objects.get_or_create(live_class_id=self.class_id, user=self.user)
        if online:
            p.connections += 1
            p.is_online = True
            p.left_at = None
        else:
            p.connections = max(p.connections - 1, 0)
            p.is_online = p.connections > 0
            p.total_seconds += int((timezone.now() - self.joined_at).total_seconds())
            if not p.is_online:
                p.left_at = timezone.now()
        p.save()

    @database_sync_to_async
    def _participants(self):
        lc = LiveClass.objects.get(pk=self.class_id)
        rows = LiveClassParticipant.objects.filter(live_class_id=self.class_id, is_removed=False).select_related("user").order_by("-is_online", "user__last_name")
        return [{"user_id": p.user_id, "name": p.user.display_name, "initials": p.user.initials, "online": p.is_online,
                 "is_host": p.user_id == lc.teacher_id or p.user.is_platform_admin, "consent": p.recording_consent} for p in rows]

    @database_sync_to_async
    def _save_chat(self, text):
        return self._chat_dict(LiveChatMessage.objects.create(live_class_id=self.class_id, user=self.user, text=text))

    @database_sync_to_async
    def _save_wb(self, op):
        lc = LiveClass.objects.get(pk=self.class_id)
        ops = lc.whiteboard
        if op["kind"] == "clear":
            ops = []
        elif op["kind"] == "undo":
            ops = ops[:-1]
        else:
            ops.append(op)
        lc.whiteboard = ops[-MAX_WB_OPS:]
        lc.save(update_fields=["whiteboard"])

    @database_sync_to_async
    def _remove(self, user_id):
        LiveClassParticipant.objects.update_or_create(live_class_id=self.class_id, user_id=user_id, defaults={"is_removed": True, "is_online": False})

    @database_sync_to_async
    def _set_consent(self, value):
        LiveClassParticipant.objects.filter(live_class_id=self.class_id, user=self.user).update(recording_consent=value)

    @database_sync_to_async
    def _reset_consent(self):
        LiveClassParticipant.objects.filter(live_class_id=self.class_id).exclude(user=self.user).update(recording_consent=None)
        LiveClassParticipant.objects.filter(live_class_id=self.class_id, user=self.user).update(recording_consent=True)

    @database_sync_to_async
    def _all_consented(self):
        lc = LiveClass.objects.get(pk=self.class_id)
        from apps.core.models import PlatformSettings

        if not (lc.recording_allowed and PlatformSettings.load().allow_class_recording):
            return False
        online = LiveClassParticipant.objects.filter(live_class=lc, is_online=True, is_removed=False)
        return online.exists() and not online.exclude(recording_consent=True).exists()
