from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timesince import timesince
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.models import User

from .models import Message, Notification
from .services import can_message, notify, push_to_user

ICONS = {
    "assignment": "bi-clipboard-plus", "grade": "bi-award", "class_upcoming": "bi-alarm", "class_rescheduled": "bi-calendar2-x",
    "class_started": "bi-broadcast", "message": "bi-chat-dots", "enrollment": "bi-person-check", "material": "bi-file-earmark-plus",
    "announcement": "bi-megaphone", "achievement": "bi-trophy", "system": "bi-info-circle",
}


@login_required
def notification_list(request):
    qs = request.user.notifications.all()
    kind = request.GET.get("kind")
    if kind:
        qs = qs.filter(kind=kind)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "notifications/list.html", {"page": page, "kinds": Notification.Kind.choices, "kind": kind, "icons": ICONS})


@login_required
def dropdown(request):
    items = request.user.notifications.all()[:10]
    return JsonResponse({
        "unread": request.user.notifications.filter(is_read=False).count(),
        "items": [{"id": n.pk, "title": n.title, "body": n.body[:140], "is_read": n.is_read, "icon": ICONS.get(n.kind, "bi-bell"),
                   "when": timesince(n.created_at)} for n in items],
    })


@login_required
def open_notification(request, pk):
    n = get_object_or_404(Notification, pk=pk, recipient=request.user)
    n.is_read = True
    n.save(update_fields=["is_read"])
    return redirect(n.url if n.url.startswith("/") else "notifications:list")


@login_required
@require_POST
def mark_all_read(request):
    request.user.notifications.filter(is_read=False).update(is_read=True)
    return redirect("notifications:list")


def _contacts(user):
    """People the user may start a conversation with."""
    from apps.courses.models import CourseEnrollment

    active = CourseEnrollment.ACTIVE_STATUSES
    if user.is_platform_admin:
        return User.objects.filter(is_active=True).exclude(pk=user.pk)
    if user.is_teacher:
        return User.objects.filter(
            Q(role__in=("teacher", "admin")) | Q(enrollments__course__teacher=user, enrollments__status__in=active),
            is_active=True).exclude(pk=user.pk).distinct()
    return User.objects.filter(
        Q(role="admin") | Q(taught_courses__enrollments__student=user, taught_courses__enrollments__status__in=active),
        is_active=True).exclude(pk=user.pk).distinct()


@login_required
def inbox(request):
    user = request.user
    partner_ids = set(Message.objects.filter(sender=user).values_list("recipient_id", flat=True)) | set(
        Message.objects.filter(recipient=user).values_list("sender_id", flat=True))
    threads = []
    for partner in User.objects.filter(pk__in=partner_ids):
        last = Message.objects.filter(Q(sender=user, recipient=partner) | Q(sender=partner, recipient=user)).order_by("-created_at").first()
        unread = Message.objects.filter(sender=partner, recipient=user, is_read=False).count()
        threads.append((partner, last, unread))
    threads.sort(key=lambda t: t[1].created_at, reverse=True)
    return render(request, "notifications/inbox.html", {"threads": threads, "contacts": _contacts(user)[:200]})


@login_required
def conversation(request, user_id):
    partner = get_object_or_404(User, pk=user_id)
    user = request.user
    history = Message.objects.filter(Q(sender=user, recipient=partner) | Q(sender=partner, recipient=user))
    if not history.exists() and not can_message(user, partner):
        raise PermissionDenied
    if request.method == "POST":
        body = request.POST.get("body", "").strip()
        if not can_message(user, partner):
            raise PermissionDenied
        if body:
            msg = Message.objects.create(sender=user, recipient=partner, body=body[:5000])
            notify(partner, Notification.Kind.MESSAGE, _("Новое сообщение от %s") % user.display_name, body[:140],
                   f"/messages/{user.pk}/")
            push_to_user(partner.pk, {"event": "message", "from": user.pk, "id": msg.pk, "body": msg.body,
                                      "created": msg.created_at.strftime("%H:%M")})
            if request.headers.get("Accept") == "application/json":
                return JsonResponse({"id": msg.pk, "body": msg.body, "created": msg.created_at.strftime("%H:%M")})
        return redirect("notifications:conversation", partner.pk)
    history.filter(recipient=user, is_read=False).update(is_read=True)
    return render(request, "notifications/conversation.html", {
        "partner": partner, "history": history.select_related("sender"), "can_reply": can_message(user, partner)})
