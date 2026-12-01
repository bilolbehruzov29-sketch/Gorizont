from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit import log_action
from apps.core.models import PlatformSettings
from apps.core.permissions import teacher_or_admin_required
from apps.notifications.models import Notification
from apps.notifications.services import notify

from . import services
from .forms import (AddStudentForm, AnnouncementForm, CourseForm, LessonForm, MaterialForm, ScheduleSlotForm,
                    StudyGroupForm)
from .models import (Course, CourseCategory, CourseEnrollment, FavoriteCourse, LearningProgress, Lesson,
                     LessonMaterial, StudyGroup, visible_courses_for)


def _error_message(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else (str(exc) or _("Недостаточно прав."))


def catalog(request):
    qs = visible_courses_for(request.user).annotate(
        n_students=Count("enrollments", filter=Q(enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES), distinct=True),
        n_lessons=Count("lessons", filter=Q(lessons__is_published=True), distinct=True),
    )
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(description__icontains=q) | Q(short_description__icontains=q)
                       | Q(teacher__first_name__icontains=q) | Q(teacher__last_name__icontains=q))
    category = request.GET.get("category")
    if category:
        qs = qs.filter(category__slug=category)
    level = request.GET.get("level")
    if level:
        qs = qs.filter(level=level)
    status = request.GET.get("status")
    if status:
        qs = qs.filter(status=status)
    sort = request.GET.get("sort", "new")
    qs = qs.order_by({"popular": "-n_students", "title": "title"}.get(sort, "-created_at"))
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    fav_ids = set(request.user.favorite_courses.values_list("course_id", flat=True)) if request.user.is_authenticated else set()
    template = "courses/catalog.html" if request.user.is_authenticated else "courses/catalog_public.html"
    return render(request, template, {
        "page": page, "categories": CourseCategory.objects.annotate(n=Count("courses")), "q": q,
        "levels": Course.Level.choices, "statuses": Course.Status.choices, "fav_ids": fav_ids,
        "filters": {"category": category, "level": level, "status": status, "sort": sort},
    })


def detail(request, slug):
    course = get_object_or_404(visible_courses_for(request.user), slug=slug)
    user = request.user
    enrollment = CourseEnrollment.objects.filter(course=course, student=user).first() if user.is_authenticated else None
    can_manage = course.can_manage(user)
    can_view = can_manage or (enrollment and enrollment.is_active)
    lessons = course.lessons.all() if can_manage else course.lessons.filter(is_published=True)
    completed_ids = set()
    if enrollment and enrollment.is_active:
        completed_ids = set(LearningProgress.objects.filter(student=user, lesson__course=course, completed=True).values_list("lesson_id", flat=True))
    ctx = {
        "course": course, "enrollment": enrollment, "can_manage": can_manage, "can_view": can_view, "lessons": lessons,
        "completed_ids": completed_ids, "progress": enrollment.progress_percent() if enrollment and enrollment.is_active else 0,
        "is_favorite": user.is_authenticated and FavoriteCourse.objects.filter(user=user, course=course).exists(),
        "slots": course.schedule_slots.select_related("group"),
        "announcements": course.announcements.all()[:5] if can_view else [],
        "upcoming_live": course.live_classes.filter(status__in=("scheduled", "live")).order_by("scheduled_start")[:3] if can_view else [],
        "participants": course.active_enrollments.select_related("student", "group")[:50] if can_view else [],
        "requires_approval": course.requires_approval(),
    }
    template = "courses/detail.html" if user.is_authenticated else "courses/detail_public.html"
    return render(request, template, ctx)


@login_required
@require_POST
def enroll(request, slug):
    course = get_object_or_404(visible_courses_for(request.user), slug=slug)
    try:
        enrollment = services.request_enrollment(course, request.user)
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, _error_message(exc))
    else:
        if enrollment.status == CourseEnrollment.Status.APPROVED:
            messages.success(request, _("Вы записаны на курс!"))
        else:
            messages.info(request, _("Заявка отправлена. Ожидайте подтверждения."))
    return redirect(course)


@login_required
@require_POST
def cancel_enrollment(request, slug):
    course = get_object_or_404(Course, slug=slug)
    enrollment = get_object_or_404(CourseEnrollment, course=course, student=request.user)
    try:
        services.cancel_enrollment(enrollment, request.user)
        messages.info(request, _("Запись отменена."))
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, _error_message(exc))
    return redirect(course)


@login_required
@require_POST
def toggle_favorite(request, slug):
    course = get_object_or_404(visible_courses_for(request.user), slug=slug)
    fav, created = FavoriteCourse.objects.get_or_create(user=request.user, course=course)
    if not created:
        fav.delete()
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"favorite": created})
    return redirect(request.POST.get("next") or course.get_absolute_url())


@login_required
def my_courses(request):
    user = request.user
    if user.is_student:
        enrollments = user.enrollments.select_related("course", "course__category", "course__teacher", "group").exclude(status="rejected")
        items = [(e, e.progress_percent() if e.is_active else 0) for e in enrollments]
        return render(request, "courses/my_student.html", {"items": items})
    qs = Course.objects.all() if user.is_platform_admin and request.GET.get("all") else Course.objects.filter(Q(teacher=user) | Q(assistants=user)).distinct()
    qs = qs.select_related("category").annotate(
        n_students=Count("enrollments", filter=Q(enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES), distinct=True),
        n_pending=Count("enrollments", filter=Q(enrollments__status="pending"), distinct=True),
        n_lessons=Count("lessons", distinct=True),
    )
    return render(request, "courses/my_teacher.html", {"courses": qs})


@login_required
def favorites(request):
    favs = request.user.favorite_courses.select_related("course", "course__category", "course__teacher")
    return render(request, "courses/favorites.html", {"favorites": favs})


@login_required
def lesson_detail(request, slug, pk):
    course = get_object_or_404(Course, slug=slug)
    lesson = get_object_or_404(Lesson, pk=pk, course=course)
    if not course.can_view_content(request.user) or (not lesson.is_published and not course.can_manage(request.user)):
        raise PermissionDenied
    progress = services.record_lesson_open(lesson, request.user)
    lessons = list(course.lessons.filter(is_published=True)) if not course.can_manage(request.user) else list(course.lessons.all())
    idx = next((i for i, l in enumerate(lessons) if l.pk == lesson.pk), 0)
    completed_ids = set(LearningProgress.objects.filter(student=request.user, lesson__course=course, completed=True).values_list("lesson_id", flat=True))
    return render(request, "courses/lesson.html", {
        "course": course, "lesson": lesson, "progress": progress, "lessons": lessons, "completed_ids": completed_ids,
        "prev": lessons[idx - 1] if idx > 0 else None, "next": lessons[idx + 1] if idx + 1 < len(lessons) else None,
        "can_manage": course.can_manage(request.user), "assignments": lesson.assignments.filter(is_published=True),
    })


@login_required
@require_POST
def lesson_complete(request, slug, pk):
    lesson = get_object_or_404(Lesson, pk=pk, course__slug=slug)
    try:
        _p, percent = services.complete_lesson(lesson, request.user)
    except PermissionDenied:
        raise
    messages.success(request, _("Урок отмечен как пройденный. Прогресс курса: %s%%") % percent)
    nxt = request.POST.get("next")
    return redirect(nxt if nxt and nxt.startswith("/") else lesson.get_absolute_url())


@login_required
def material_download(request, pk):
    material = get_object_or_404(LessonMaterial.objects.select_related("lesson__course"), pk=pk)
    if not material.lesson.course.can_view_content(request.user):
        raise PermissionDenied
    if not material.file:
        raise Http404
    return FileResponse(material.file.open("rb"), as_attachment=True, filename=material.file.name.rsplit("/", 1)[-1])


# ---------------- Course management (teacher of the course or admin) ----------------
def _managed_course(request, slug):
    course = get_object_or_404(Course, slug=slug)
    if not course.can_manage(request.user):
        raise PermissionDenied
    return course


@teacher_or_admin_required
def course_create(request):
    user = request.user
    if user.is_teacher and not PlatformSettings.load().allow_teacher_course_creation:
        messages.error(request, _("Создание курсов учителями отключено администратором."))
        return redirect("courses:my")
    form = CourseForm(request.POST or None, request.FILES or None, user=user)
    if request.method == "POST" and form.is_valid():
        course = form.save(commit=False)
        if not user.is_platform_admin:
            course.teacher = user
        course.created_by = user
        course.save()
        log_action(user, "course.create", f"Created course {course}", course, request)
        messages.success(request, _("Курс создан. Добавьте уроки."))
        return redirect("courses:manage_lessons", course.slug)
    return render(request, "courses/manage/course_form.html", {"form": form, "is_new": True})


@login_required
def course_edit(request, slug):
    course = _managed_course(request, slug)
    old_teacher = course.teacher_id
    form = CourseForm(request.POST or None, request.FILES or None, instance=course, user=request.user)
    if request.method == "POST" and form.is_valid():
        course = form.save()
        log_action(request.user, "course.update", f"Updated course {course}", course, request)
        if course.teacher_id != old_teacher:
            log_action(request.user, "course.assign_teacher", f"Assigned {course.teacher} to {course}", course, request)
            notify(course.teacher, Notification.Kind.SYSTEM, _("Вы назначены преподавателем курса «%s»") % course.title, url=course.get_absolute_url())
        messages.success(request, _("Изменения сохранены."))
        return redirect("courses:edit", course.slug)
    return render(request, "courses/manage/course_form.html", {"form": form, "course": course, "tab": "edit"})


@login_required
@require_POST
def course_delete(request, slug):
    course = _managed_course(request, slug)
    if not request.user.is_platform_admin:
        raise PermissionDenied
    log_action(request.user, "course.delete", f"Deleted course {course}", course, request)
    course.delete()
    messages.success(request, _("Курс удалён."))
    return redirect("core:admin_courses")


@login_required
def manage_lessons(request, slug):
    course = _managed_course(request, slug)
    return render(request, "courses/manage/lessons.html", {"course": course, "lessons": course.lessons.annotate(n_materials=Count("materials")), "tab": "lessons"})


@login_required
def lesson_form(request, slug, pk=None):
    course = _managed_course(request, slug)
    lesson = get_object_or_404(Lesson, pk=pk, course=course) if pk else None
    initial = {"order": course.lessons.count() + 1} if not lesson else None
    form = LessonForm(request.POST or None, instance=lesson, initial=initial)
    material_form = MaterialForm()
    if request.method == "POST" and form.is_valid():
        is_new = lesson is None
        lesson = form.save(commit=False)
        lesson.course = course
        lesson.save()
        if is_new and lesson.is_published:
            services.notify_new_material(lesson, _("Новый урок: %s") % lesson.title)
        messages.success(request, _("Урок сохранён."))
        return redirect("courses:lesson_edit", course.slug, lesson.pk)
    return render(request, "courses/manage/lesson_form.html", {
        "course": course, "lesson": lesson, "form": form, "material_form": material_form, "tab": "lessons",
    })


@login_required
@require_POST
def lesson_delete(request, slug, pk):
    course = _managed_course(request, slug)
    get_object_or_404(Lesson, pk=pk, course=course).delete()
    messages.success(request, _("Урок удалён."))
    return redirect("courses:manage_lessons", course.slug)


@login_required
@require_POST
def material_add(request, slug, pk):
    course = _managed_course(request, slug)
    lesson = get_object_or_404(Lesson, pk=pk, course=course)
    form = MaterialForm(request.POST, request.FILES)
    if form.is_valid():
        m = form.save(commit=False)
        m.lesson, m.uploaded_by = lesson, request.user
        m.save()
        services.notify_new_material(lesson, m.title)
        messages.success(request, _("Материал добавлен."))
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("courses:lesson_edit", course.slug, lesson.pk)


@login_required
@require_POST
def material_delete(request, slug, pk):
    course = _managed_course(request, slug)
    m = get_object_or_404(LessonMaterial, pk=pk, lesson__course=course)
    lesson_pk = m.lesson_id
    m.file.delete(save=False)
    m.delete()
    return redirect("courses:lesson_edit", course.slug, lesson_pk)


@login_required
def manage_students(request, slug):
    course = _managed_course(request, slug)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            form = AddStudentForm(request.POST, course=course)
            if form.is_valid():
                try:
                    services.admin_enroll(course, form.cleaned_data["student"], request.user, form.cleaned_data["group"], request)
                    messages.success(request, _("Ученик добавлен."))
                except (ValidationError, PermissionDenied) as exc:
                    messages.error(request, _error_message(exc))
        else:
            enrollment = get_object_or_404(CourseEnrollment, pk=request.POST.get("enrollment"), course=course)
            try:
                if action in ("approve", "reject"):
                    services.decide_enrollment(enrollment, request.user, action == "approve", request)
                elif action == "group":
                    gid = request.POST.get("group")
                    enrollment.group = course.groups.filter(pk=gid).first() if gid else None
                    enrollment.save(update_fields=["group"])
                elif action == "remove":
                    services.cancel_enrollment(enrollment, request.user)
                    log_action(request.user, "enrollment.remove", f"Removed {enrollment.student} from {course}", enrollment, request)
                elif action == "complete":
                    services.complete_course(enrollment, request.user)
                    messages.success(request, _("Курс завершён, сертификат выдан."))
            except (ValidationError, PermissionDenied) as exc:
                messages.error(request, _error_message(exc))
        return redirect("courses:manage_students", course.slug)
    enrollments = course.enrollments.select_related("student", "group").exclude(status="cancelled").order_by("status", "student__last_name")
    rows = [(e, e.progress_percent()) for e in enrollments]
    return render(request, "courses/manage/students.html", {
        "course": course, "rows": rows, "add_form": AddStudentForm(course=course), "groups": course.groups.all(), "tab": "students",
    })


@login_required
def manage_groups(request, slug):
    course = _managed_course(request, slug)
    form = StudyGroupForm(request.POST or None)
    if request.method == "POST":
        if request.POST.get("delete"):
            course.groups.filter(pk=request.POST["delete"]).delete()
            return redirect("courses:manage_groups", course.slug)
        if form.is_valid():
            g = form.save(commit=False)
            g.course = course
            if StudyGroup.objects.filter(course=course, name=g.name).exists():
                form.add_error("name", _("Группа с таким названием уже есть."))
            else:
                g.save()
                messages.success(request, _("Группа создана."))
                return redirect("courses:manage_groups", course.slug)
    groups = course.groups.annotate(n=Count("enrollments", filter=Q(enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES)))
    return render(request, "courses/manage/groups.html", {"course": course, "groups": groups, "form": form, "tab": "groups"})


@login_required
def manage_schedule(request, slug):
    course = _managed_course(request, slug)
    form = ScheduleSlotForm(request.POST or None, course=course)
    if request.method == "POST":
        if request.POST.get("delete"):
            course.schedule_slots.filter(pk=request.POST["delete"]).delete()
            return redirect("courses:manage_schedule", course.slug)
        if form.is_valid():
            slot = form.save(commit=False)
            slot.course = course
            slot.save()
            messages.success(request, _("Слот расписания добавлен."))
            return redirect("courses:manage_schedule", course.slug)
    return render(request, "courses/manage/schedule.html", {"course": course, "slots": course.schedule_slots.select_related("group"), "form": form, "tab": "schedule"})


@login_required
def manage_announcements(request, slug):
    course = _managed_course(request, slug)
    form = AnnouncementForm(request.POST or None, course=course)
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        a.course, a.author = course, request.user
        a.save()
        from apps.accounts.models import User

        recipients = User.objects.filter(enrollments__course=course, enrollments__status="approved")
        if a.group_id:
            recipients = recipients.filter(enrollments__group=a.group)
        notify(recipients.distinct(), Notification.Kind.ANNOUNCEMENT, f"{course.title}: {a.title}", a.body[:200], course.get_absolute_url())
        messages.success(request, _("Объявление отправлено."))
        return redirect("courses:manage_announcements", course.slug)
    return render(request, "courses/manage/announcements.html", {"course": course, "form": form, "items": course.announcements.select_related("group", "author"), "tab": "announcements"})


@login_required
def explore(request):
    """LEARNING discovery: recommendations, categories, new and popular courses."""
    user = request.user
    base = visible_courses_for(user).filter(is_published=True).annotate(
        n_students=Count("enrollments", filter=Q(enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES), distinct=True),
        n_lessons=Count("lessons", filter=Q(lessons__is_published=True), distinct=True))
    enrolled_ids = set(user.enrollments.exclude(status__in=("cancelled", "rejected")).values_list("course_id", flat=True)) if user.is_student else set()
    liked_cats = set(Course.objects.filter(pk__in=enrolled_ids).values_list("category_id", flat=True))
    open_courses = base.filter(status__in=("open", "in_progress")).exclude(pk__in=enrolled_ids)
    recommended = list(open_courses.filter(category_id__in=liked_cats).order_by("-n_students")[:3]) if liked_cats else []
    if len(recommended) < 3:
        recommended += list(open_courses.exclude(pk__in=[c.pk for c in recommended]).order_by("-n_students")[:3 - len(recommended)])
    fav_ids = set(user.favorite_courses.values_list("course_id", flat=True))
    return render(request, "courses/explore.html", {
        "recommended": recommended, "newest": open_courses.order_by("-created_at")[:6], "popular": base.order_by("-n_students")[:6],
        "categories": CourseCategory.objects.annotate(n=Count("courses", filter=Q(courses__is_published=True))).filter(n__gt=0),
        "fav_ids": fav_ids, "personal": bool(liked_cats)})
