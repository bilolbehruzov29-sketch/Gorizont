from datetime import timedelta

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit import log_action
from apps.core.models import PlatformSettings
from apps.core.permissions import teacher_or_admin_required
from apps.notifications.models import Notification
from apps.notifications.services import notify

from .consumers import room_group
from .forms import LiveClassForm
from .ice import ice_servers_for
from .models import LiveClass, LiveClassParticipant, LiveRecording


def _push_room(lc, payload):
    layer = get_channel_layer()
    try:
        async_to_sync(layer.group_send)(room_group(lc.pk), {"type": "class_event", "payload": payload})
    except Exception:  # pragma: no cover - realtime is best effort
        pass


@login_required
def class_list(request):
    user = request.user
    now = timezone.now()
    qs = LiveClass.objects.select_related("course", "teacher", "group")
    if user.is_platform_admin:
        pass
    elif user.is_teacher:
        qs = qs.filter(Q(teacher=user) | Q(course__teacher=user)).distinct()
    else:
        qs = qs.filter(course__enrollments__student=user, course__enrollments__status__in=("approved", "completed")).distinct()
    upcoming = [c for c in qs.filter(status__in=("scheduled", "live"), scheduled_start__gte=now - timedelta(hours=3)).order_by("scheduled_start") if c.can_join(user)]
    past = qs.filter(Q(status__in=("ended", "cancelled")) | Q(scheduled_start__lt=now - timedelta(hours=3))).order_by("-scheduled_start")[:30]
    return render(request, "live/list.html", {"upcoming": upcoming, "past": past})


@teacher_or_admin_required
def class_form(request, pk=None):
    lc = get_object_or_404(LiveClass, pk=pk) if pk else None
    if lc and not lc.can_host(request.user):
        raise PermissionDenied
    initial = {"course": request.GET.get("course")} if not lc else None
    old_start = lc.scheduled_start if lc else None
    form = LiveClassForm(request.POST or None, instance=lc, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not lc:
            obj.teacher = request.user if request.user.is_teacher else obj.course.teacher
        rescheduled = lc is not None and old_start != obj.scheduled_start
        if rescheduled:
            obj.rescheduled_from = old_start
            obj.reminder_sent = False
        obj.save()
        when = timezone.localtime(obj.scheduled_start).strftime("%d.%m.%Y %H:%M")
        if not lc:
            notify(obj.invited_students(), Notification.Kind.CLASS_UPCOMING, _("Новый онлайн-урок: %s") % obj.title, when, obj.get_absolute_url())
        elif rescheduled:
            notify(obj.invited_students(), Notification.Kind.CLASS_RESCHEDULED, _("Урок перенесён: %s") % obj.title,
                   _("Новое время: %s") % when, obj.get_absolute_url())
            log_action(request.user, "live.reschedule", f"Rescheduled {obj} from {old_start}", obj, request)
        messages.success(request, _("Онлайн-урок сохранён."))
        return redirect(obj)
    return render(request, "live/form.html", {"form": form, "lc": lc})


@login_required
def class_detail(request, pk):
    lc = get_object_or_404(LiveClass.objects.select_related("course", "teacher", "group"), pk=pk)
    if not (lc.can_join(request.user) or lc.course.can_manage(request.user) or
            lc.course.enrollments.filter(student=request.user, status__in=("approved", "completed")).exists()):
        raise PermissionDenied
    return render(request, "live/detail.html", {
        "lc": lc, "is_host": lc.can_host(request.user), "can_join": lc.can_join(request.user),
        "attendance": lc.participants.select_related("user").order_by("-total_seconds") if lc.can_host(request.user) else None,
        "recordings": lc.recordings.all() if lc.course.can_view_content(request.user) else [],
        "invited": lc.invited_students().count()})


@login_required
@require_POST
def class_start(request, pk):
    lc = get_object_or_404(LiveClass, pk=pk)
    if not lc.can_host(request.user):
        raise PermissionDenied
    if lc.status in (LiveClass.Status.SCHEDULED, LiveClass.Status.LIVE):
        if lc.status != LiveClass.Status.LIVE:
            lc.status, lc.started_at = LiveClass.Status.LIVE, timezone.now()
            lc.save(update_fields=["status", "started_at"])
            notify(lc.invited_students(), Notification.Kind.CLASS_STARTED, _("Урок начался: %s") % lc.title,
                   _("Нажмите, чтобы присоединиться"), f"/live/{lc.pk}/room/")
            _push_room(lc, {"type": "class_started"})
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"status": lc.status})
    return redirect("live:room", lc.pk)


@login_required
@require_POST
def class_end(request, pk):
    lc = get_object_or_404(LiveClass, pk=pk)
    if not lc.can_host(request.user):
        raise PermissionDenied
    lc.status, lc.ended_at = LiveClass.Status.ENDED, timezone.now()
    lc.save(update_fields=["status", "ended_at"])
    LiveClassParticipant.objects.filter(live_class=lc).update(is_online=False, connections=0)
    _push_room(lc, {"type": "class_ended"})
    from apps.gamification.services import evaluate_achievements

    for p in lc.participants.select_related("user"):
        evaluate_achievements(p.user)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"status": lc.status})
    messages.success(request, _("Урок завершён."))
    return redirect(lc)


@login_required
@require_POST
def class_cancel(request, pk):
    lc = get_object_or_404(LiveClass, pk=pk)
    if not lc.can_host(request.user):
        raise PermissionDenied
    lc.status = LiveClass.Status.CANCELLED
    lc.save(update_fields=["status"])
    notify(lc.invited_students(), Notification.Kind.CLASS_RESCHEDULED, _("Урок отменён: %s") % lc.title, url=lc.get_absolute_url())
    log_action(request.user, "live.cancel", f"Cancelled {lc}", lc, request)
    return redirect(lc)


@login_required
def room(request, pk):
    lc = get_object_or_404(LiveClass.objects.select_related("course", "teacher"), pk=pk)
    if not lc.can_join(request.user):
        raise PermissionDenied
    if lc.status in (LiveClass.Status.ENDED, LiveClass.Status.CANCELLED):
        messages.info(request, _("Этот урок уже завершён."))
        return redirect(lc)
    return render(request, "live/room.html", {
        "lc": lc, "is_host": lc.can_host(request.user), "ice_servers": ice_servers_for(request.user),
        "recording_enabled": lc.recording_allowed and PlatformSettings.load().allow_class_recording})


@login_required
@require_POST
def recording_upload(request, pk):
    lc = get_object_or_404(LiveClass, pk=pk)
    if not lc.can_host(request.user):
        raise PermissionDenied
    if not (lc.recording_allowed and PlatformSettings.load().allow_class_recording):
        return JsonResponse({"error": _("Запись запрещена настройками приватности.")}, status=403)
    consented = list(lc.participants.filter(recording_consent=True).values_list("user_id", flat=True))
    refused = lc.participants.filter(recording_consent=False).exists()
    if refused:
        return JsonResponse({"error": _("Не все участники дали согласие на запись.")}, status=403)
    f = request.FILES.get("file")
    if not f or f.size > 500 * 1024 * 1024:
        return JsonResponse({"error": "invalid file"}, status=400)
    head = f.read(4)
    f.seek(0)
    if head != b"\x1a\x45\xdf\xa3":  # WebM/Matroska EBML header
        return JsonResponse({"error": "invalid format"}, status=400)
    rec = LiveRecording.objects.create(live_class=lc, file=f, created_by=request.user, consented_user_ids=consented)
    log_action(request.user, "live.recording", f"Saved recording of {lc}", rec, request, consented=consented)
    return JsonResponse({"id": rec.pk})


@login_required
def recording_download(request, pk):
    rec = get_object_or_404(LiveRecording.objects.select_related("live_class__course"), pk=pk)
    lc = rec.live_class
    if not (lc.can_host(request.user) or request.user.pk in rec.consented_user_ids or lc.course.can_manage(request.user)):
        raise PermissionDenied
    return FileResponse(rec.file.open("rb"), as_attachment=True, filename=f"lesson-{lc.pk}-{rec.pk}.webm")
