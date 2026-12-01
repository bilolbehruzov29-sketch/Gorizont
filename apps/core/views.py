import mimetypes
import os

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit import log_action
from apps.accounts.forms import AdminUserForm
from apps.accounts.models import AuditLog, User
from apps.courses.forms import CategoryForm
from apps.courses.models import Course, CourseCategory, CourseEnrollment, Lesson, visible_courses_for

from . import dashboards
from .forms import PlatformSettingsForm
from .models import PlatformSettings
from .permissions import admin_required, teacher_or_admin_required


def landing(request):
    if request.user.is_authenticated:
        return redirect("core:hub")
    featured = visible_courses_for(request.user).filter(status__in=("open", "in_progress"))[:3]
    stats = {
        "courses": Course.objects.filter(is_published=True).count(),
        "students": User.objects.filter(role="student").count(),
        "teachers": User.objects.filter(role="teacher").count(),
        "lessons": Lesson.objects.filter(is_published=True, course__is_published=True).count(),
        "categories": CourseCategory.objects.count(),
    }
    return render(request, "core/landing.html", {"featured": featured, "stats": stats, "categories": CourseCategory.objects.all()[:8]})


@login_required
def dashboard(request):
    user = request.user
    if user.is_platform_admin:
        return render(request, "core/dashboard_admin.html", dashboards.admin_dashboard())
    if user.role == "school_teacher":
        return redirect("school:overview")
    if user.is_teacher:
        return render(request, "core/dashboard_teacher.html", dashboards.teacher_dashboard(user))
    return render(request, "core/dashboard_student.html", dashboards.student_dashboard(user))


@login_required
def search(request):
    from apps.ai_tutor.models import VideoResource
    from apps.library.models import visible_library_items

    q = request.GET.get("q", "").strip()
    results = {}
    if len(q) >= 2:
        user = request.user
        results["courses"] = visible_courses_for(user).filter(Q(title__icontains=q) | Q(description__icontains=q))[:10]
        lesson_qs = Lesson.objects.filter(Q(title__icontains=q) | Q(content__icontains=q) | Q(summary__icontains=q)).select_related("course")
        if not user.is_platform_admin:
            lesson_qs = lesson_qs.filter(
                Q(course__teacher=user) | Q(is_published=True, course__enrollments__student=user, course__enrollments__status__in=("approved", "completed"))
            ).distinct()
        results["lessons"] = lesson_qs[:10]
        results["library"] = visible_library_items(user).filter(Q(title__icontains=q) | Q(description__icontains=q))[:10]
        results["videos"] = VideoResource.objects.filter(Q(title__icontains=q) | Q(description__icontains=q))[:8]
        if user.is_platform_admin or user.is_teacher:
            people = User.objects.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q) | Q(email__icontains=q))
            if not user.is_platform_admin:
                people = people.filter(Q(role="teacher") | Q(enrollments__course__teacher=user)).distinct()
            results["people"] = people[:10]
        else:
            results["people"] = User.objects.filter(role="teacher", is_active=True).filter(Q(first_name__icontains=q) | Q(last_name__icontains=q))[:5]
    total = sum(len(v) for v in results.values())
    return render(request, "core/search.html", {"q": q, "results": results, "total": total})


@login_required
def learning_history(request):
    from apps.ai_tutor.models import VideoWatchHistory
    from apps.assessments.models import AssignmentSubmission, ExamAttempt
    from apps.courses.models import LearningProgress

    user = request.user
    events = []
    for p in LearningProgress.objects.filter(student=user).select_related("lesson", "lesson__course")[:50]:
        events.append({"when": p.completed_at or p.last_opened_at, "icon": "bi-check-circle" if p.completed else "bi-book",
                       "title": p.lesson.title, "sub": p.lesson.course.title, "url": p.lesson.get_absolute_url(),
                       "kind": _("Урок пройден") if p.completed else _("Урок открыт")})
    for s in AssignmentSubmission.objects.filter(student=user).select_related("assignment")[:50]:
        events.append({"when": s.submitted_at, "icon": "bi-clipboard-check", "title": s.assignment.title, "sub": s.get_status_display(),
                       "url": s.assignment.get_absolute_url(), "kind": _("Задание сдано")})
    for a in ExamAttempt.objects.filter(student=user).exclude(status="in_progress").select_related("exam")[:50]:
        events.append({"when": a.finished_at or a.started_at, "icon": "bi-ui-checks", "title": a.exam.title, "sub": f"{a.percent}%",
                       "url": a.exam.get_absolute_url(), "kind": _("Тест")})
    for v in VideoWatchHistory.objects.filter(user=user).select_related("video")[:50]:
        events.append({"when": v.last_watched_at, "icon": "bi-play-btn", "title": v.video.title, "sub": v.video.channel_title,
                       "url": v.video.get_absolute_url(), "kind": _("Видео")})
    events.sort(key=lambda e: e["when"], reverse=True)
    return render(request, "core/history.html", {"events": events[:120]})


@login_required
def protected_media(request, path):
    """Only public/ files are served directly; private files have dedicated permission-checked views."""
    if not path.startswith(settings.PUBLIC_MEDIA_PREFIX) or ".." in path:
        raise Http404
    full = os.path.join(settings.MEDIA_ROOT, path)
    if not os.path.isfile(full):
        raise Http404
    ctype, _enc = mimetypes.guess_type(full)
    return FileResponse(open(full, "rb"), content_type=ctype or "application/octet-stream")


# ---------------- Super Admin management ----------------
@admin_required
def admin_users(request):
    qs = User.objects.all().order_by("-date_joined")
    q, role, state = request.GET.get("q", "").strip(), request.GET.get("role"), request.GET.get("state")
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    if role:
        qs = qs.filter(role=role)
    if state == "blocked":
        qs = qs.filter(is_active=False)
    elif state == "active":
        qs = qs.filter(is_active=True)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    counts = User.objects.aggregate(
        students=Count("id", filter=Q(role="student")), teachers=Count("id", filter=Q(role="teacher")),
        admins=Count("id", filter=Q(role="admin")), blocked=Count("id", filter=Q(is_active=False)))
    return render(request, "core/admin/users.html", {"page": page, "q": q, "role": role, "state": state, "roles": User.Role.choices, "counts": counts})


@admin_required
def admin_user_form(request, pk=None):
    target = get_object_or_404(User, pk=pk) if pk else None
    initial = {"role": request.GET.get("role")} if not target and request.GET.get("role") else None
    form = AdminUserForm(request.POST or None, instance=target, initial=initial)
    if request.method == "POST" and form.is_valid():
        if target == request.user and (form.cleaned_data["role"] != "admin" or not form.cleaned_data["is_active"]):
            messages.error(request, _("Нельзя понизить или заблокировать собственную учётную запись."))
        else:
            was_active = target.is_active if target else True
            user = form.save()
            log_action(request.user, "user.update" if target else "user.create",
                       f"{'Updated' if target else 'Created'} user {user} ({user.role})", user, request)
            if was_active and not user.is_active:
                log_action(request.user, "user.block", f"Blocked {user}", user, request, reason=user.blocked_reason)
            messages.success(request, _("Пользователь сохранён."))
            return redirect("core:admin_users")
    return render(request, "core/admin/user_form.html", {"form": form, "target": target})


@admin_required
@require_POST
def admin_user_toggle_block(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target == request.user:
        messages.error(request, _("Нельзя заблокировать себя."))
        return redirect("core:admin_users")
    target.is_active = not target.is_active
    target.blocked_reason = "" if target.is_active else request.POST.get("reason", "")[:255]
    target.save(update_fields=["is_active", "blocked_reason"])
    log_action(request.user, "user.unblock" if target.is_active else "user.block",
               f"{'Restored' if target.is_active else 'Blocked'} {target}", target, request, reason=target.blocked_reason)
    messages.success(request, _("Аккаунт восстановлен.") if target.is_active else _("Аккаунт заблокирован."))
    return redirect(request.POST.get("next") or "core:admin_users")


@admin_required
@require_POST
def admin_user_delete(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target == request.user:
        messages.error(request, _("Нельзя удалить себя."))
        return redirect("core:admin_users")
    if target.taught_courses.exists():
        messages.error(request, _("Сначала переназначьте курсы этого учителя."))
        return redirect("core:admin_users")
    log_action(request.user, "user.delete", f"Deleted user {target} <{target.email}>", target, request)
    target.delete()
    messages.success(request, _("Пользователь удалён."))
    return redirect("core:admin_users")


@admin_required
def admin_courses(request):
    qs = Course.objects.select_related("category", "teacher").annotate(
        n_students=Count("enrollments", filter=Q(enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES), distinct=True),
        n_pending=Count("enrollments", filter=Q(enrollments__status="pending"), distinct=True),
        n_lessons=Count("lessons", distinct=True))
    q, status = request.GET.get("q", "").strip(), request.GET.get("status")
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(teacher__last_name__icontains=q))
    if status:
        qs = qs.filter(status=status)
    if request.method == "POST":
        course = get_object_or_404(Course, pk=request.POST.get("course"))
        new_status = request.POST.get("status")
        if new_status in Course.Status.values:
            course.status = new_status
            course.save(update_fields=["status"])
            log_action(request.user, "course.status", f"Course {course} status → {new_status}", course, request)
        teacher_id = request.POST.get("teacher")
        if teacher_id:
            teacher = get_object_or_404(User, pk=teacher_id, role="teacher")
            if teacher.pk != course.teacher_id:
                course.teacher = teacher
                course.save(update_fields=["teacher"])
                log_action(request.user, "course.assign_teacher", f"Assigned {teacher} to {course}", course, request)
        messages.success(request, _("Курс обновлён."))
        return redirect(request.get_full_path())
    return render(request, "core/admin/courses.html", {
        "courses": qs.order_by("-created_at"), "q": q, "status": status, "statuses": Course.Status.choices,
        "teachers": User.objects.filter(role="teacher", is_active=True)})


@teacher_or_admin_required
def admin_enrollments(request):
    from apps.courses import services

    qs = CourseEnrollment.objects.select_related("student", "course", "group")
    if not request.user.is_platform_admin:
        qs = qs.filter(course__teacher=request.user)
    status = request.GET.get("status", "pending")
    if status:
        qs = qs.filter(status=status)
    if request.method == "POST":
        ids = request.POST.getlist("ids")
        approve = request.POST.get("action") == "approve"
        done = 0
        for e in qs.model.objects.filter(pk__in=ids).select_related("course"):
            try:
                services.decide_enrollment(e, request.user, approve, request)
                done += 1
            except Exception as exc:  # PermissionDenied / ValidationError
                messages.error(request, f"{e.student}: {exc}")
        if done:
            messages.success(request, _("Обработано заявок: %d") % done)
        return redirect(request.get_full_path())
    page = Paginator(qs.order_by("-requested_at"), 30).get_page(request.GET.get("page"))
    return render(request, "core/admin/enrollments.html", {"page": page, "status": status, "statuses": CourseEnrollment.Status.choices})


@admin_required
def admin_categories(request, pk=None):
    instance = get_object_or_404(CourseCategory, pk=pk) if pk else None
    form = CategoryForm(request.POST or None, instance=instance)
    if request.method == "POST":
        if request.POST.get("delete"):
            cat = get_object_or_404(CourseCategory, pk=request.POST["delete"])
            if cat.courses.exists():
                messages.error(request, _("В категории есть курсы — удаление невозможно."))
            else:
                log_action(request.user, "category.delete", f"Deleted category {cat}", cat, request)
                cat.delete()
            return redirect("core:admin_categories")
        if form.is_valid():
            cat = form.save()
            log_action(request.user, "category.save", f"Saved category {cat}", cat, request)
            messages.success(request, _("Категория сохранена."))
            return redirect("core:admin_categories")
    cats = CourseCategory.objects.annotate(n=Count("courses"))
    return render(request, "core/admin/categories.html", {"categories": cats, "form": form, "instance": instance})


@admin_required
def admin_audit(request):
    qs = AuditLog.objects.select_related("actor")
    action, actor = request.GET.get("action", "").strip(), request.GET.get("actor", "").strip()
    if action:
        qs = qs.filter(action__icontains=action)
    if actor:
        qs = qs.filter(Q(actor__username__icontains=actor) | Q(actor__email__icontains=actor))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    actions = AuditLog.objects.values_list("action", flat=True).distinct().order_by("action")
    return render(request, "core/admin/audit.html", {"page": page, "action": action, "actor": actor, "actions": actions})


@admin_required
def admin_settings(request):
    from .context_processors import integration_status

    obj = PlatformSettings.load()
    form = PlatformSettingsForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action(request.user, "settings.update", "Updated platform settings", obj, request, changed=form.changed_data)
        messages.success(request, _("Настройки сохранены."))
        return redirect("core:admin_settings")
    return render(request, "core/admin/settings.html", {"form": form, "status": integration_status()})


@login_required
def hub(request):
    """Entry screen after login: choose SCHOOL or LEARNING."""
    from apps.school import services as school_services

    user = request.user
    ctx = {"school": school_services.hub_summary(user), "learning": dashboards.learning_hub_summary(user)}
    return render(request, "core/hub.html", ctx)


@admin_required
def admin_broadcast(request):
    """Send a notification to all users of a role (or everyone)."""
    from apps.notifications.models import Notification
    from apps.notifications.services import notify

    roles = [("", _("Все пользователи"))] + list(User.Role.choices)
    if request.method == "POST":
        title, body, role = request.POST.get("title", "").strip()[:200], request.POST.get("body", "").strip()[:2000], request.POST.get("role", "")
        if not title:
            messages.error(request, _("Укажите заголовок."))
        else:
            qs = User.objects.filter(is_active=True)
            if role:
                qs = qs.filter(role=role)
            sent = len(notify(list(qs), Notification.Kind.ANNOUNCEMENT, title, body))
            log_action(request.user, "notify.broadcast", f"Broadcast '{title}' to {role or 'all'} ({sent})", request=request)
            messages.success(request, _("Отправлено уведомлений: %d") % sent)
            return redirect("core:admin_broadcast")
    from apps.notifications.models import Notification as N

    recent = N.objects.filter(kind="announcement").values("title", "created_at").order_by("-created_at")[:200]
    seen, history = set(), []
    for r in recent:
        if r["title"] not in seen:
            seen.add(r["title"])
            history.append(r)
    return render(request, "core/admin/broadcast.html", {"roles": roles, "history": history[:15]})
