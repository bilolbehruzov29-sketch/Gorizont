from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit import log_action
from apps.accounts.forms import BootstrapMixin
from apps.accounts.models import User
from apps.core.permissions import admin_required

from . import models as m
from .admin_config import CRUD
from .integrations.importers import DATASETS, Importer, ImportError_


def _config(key):
    cfg = CRUD.get(key)
    if not cfg:
        raise Http404
    return cfg


def _form_class(cfg):
    class F(BootstrapMixin, forms.ModelForm):
        class Meta:
            model = cfg["model"]
            fields = cfg["fields"]
            widgets = {n: forms.Textarea(attrs={"rows": 3}) for n in ("description", "body", "notes", "address")}

        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            if "user" in self.fields:
                roles = ("student",) if cfg["model"] is m.SchoolStudentProfile else ("teacher", "school_teacher")
                self.fields["user"].queryset = User.objects.filter(role__in=roles, is_active=True)
            self._bootstrap()

    return F


def _value(obj, attr):
    v = getattr(obj, attr)
    v = v() if callable(v) else v
    if isinstance(v, bool):
        return "✓" if v else "—"
    if hasattr(v, "strftime"):
        return timezone.localtime(v).strftime("%d.%m.%Y") if hasattr(v, "tzinfo") else v.strftime("%d.%m.%Y")
    return v if v not in (None, "") else "—"


@admin_required
def admin_home(request):
    stats = {
        "schools": m.School.objects.count(), "classes": m.SchoolClass.objects.count(), "students": m.SchoolStudentProfile.objects.count(),
        "teachers": m.SchoolTeacher.objects.count(), "textbooks_verified": m.SchoolTextbook.objects.filter(verification="verified").count(),
        "textbooks_pending": m.SchoolTextbook.objects.filter(verification="unverified").count(),
    }
    integrations = dict(m.SchoolIntegration.objects.values_list("status").annotate(n=Count("id")))
    imports = m.SchoolSyncHistory.objects.select_related("user")[:10]
    unconfirmed = m.SchoolStudentProfile.objects.filter(confirmed_by_school=False, confirmed_by_student=True).select_related("user", "school", "school_class")[:10]
    return render(request, "school/admin/home.html", {"stats": stats, "integrations": integrations, "imports": imports, "unconfirmed": unconfirmed,
                                                      "status_labels": dict(m.SchoolIntegration.Status.choices)})


@admin_required
def admin_list(request, key):
    cfg = _config(key)
    qs = cfg["model"].objects.all()
    q = request.GET.get("q", "").strip()
    if q:
        cond = Q()
        for f in cfg["search"]:
            cond |= Q(**{f"{f}__icontains": q})
        qs = qs.filter(cond)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    rows = [(obj, [_value(obj, a) for a, _l in cfg["columns"]]) for obj in page]
    return render(request, "school/admin/list.html", {"cfg": cfg, "key": key, "page": page, "rows": rows, "q": q,
                                                      "headers": [lbl for _a, lbl in cfg["columns"]]})


@admin_required
def admin_form(request, key, pk=None):
    cfg = _config(key)
    obj = get_object_or_404(cfg["model"], pk=pk) if pk else None
    form = _form_class(cfg)(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        log_action(request.user, f"school.{key}.{'update' if obj else 'create'}", f"{cfg['title']}: {saved}", saved, request)
        messages.success(request, _("Сохранено."))
        return redirect("school:admin_list", key)
    return render(request, "school/admin/form.html", {"cfg": cfg, "key": key, "form": form, "obj": obj})


@admin_required
@require_POST
def admin_delete(request, key, pk):
    cfg = _config(key)
    obj = get_object_or_404(cfg["model"], pk=pk)
    log_action(request.user, f"school.{key}.delete", f"{cfg['title']}: {obj}", obj, request)
    try:
        obj.delete()
        messages.success(request, _("Удалено."))
    except Exception as exc:  # protected relations
        messages.error(request, str(exc))
    return redirect("school:admin_list", key)


@admin_required
def admin_textbooks(request):
    """Review queue: verify/reject catalogue entries (only verified ones are matched to students)."""
    if request.method == "POST":
        tb = get_object_or_404(m.SchoolTextbook, pk=request.POST.get("textbook"))
        decision = request.POST.get("decision")
        if decision in ("verified", "rejected", "unverified"):
            if decision == "verified" and not (tb.source_name and (tb.source_url or tb.pdf)):
                messages.error(request, _("Для проверки нужен источник (название и ссылка или файл)."))
            else:
                tb.verification, tb.verified_by, tb.verified_at = decision, request.user, timezone.now()
                tb.save(update_fields=["verification", "verified_by", "verified_at"])
                log_action(request.user, "school.textbook.verify", f"{tb} → {decision}", tb, request)
                messages.success(request, _("Статус учебника обновлён."))
        return redirect(request.get_full_path())
    status = request.GET.get("status", "unverified")
    qs = m.SchoolTextbook.objects.select_related("curriculum", "verified_by")
    if status:
        qs = qs.filter(verification=status)
    return render(request, "school/admin/textbooks.html", {"items": qs, "status": status, "statuses": m.SchoolTextbook.Verification.choices})


@admin_required
def admin_integrations(request):
    """Status of student integrations. Tokens are never displayed or exportable."""
    qs = m.SchoolIntegration.objects.select_related("user").order_by("-updated_at")
    return render(request, "school/admin/integrations.html", {"items": qs})


class ClassImportForm(BootstrapMixin, forms.Form):
    dataset = forms.ChoiceField(label=_("Тип данных"), choices=[(k, v["label"]) for k, v in DATASETS.items()])
    school_class = forms.ModelChoiceField(label=_("Класс"), queryset=m.SchoolClass.objects.select_related("school"))
    student = forms.ModelChoiceField(label=_("Ученик (для оценок и посещаемости)"), queryset=User.objects.filter(role="student"), required=False)
    file = forms.FileField(label=_("CSV-файл"))
    confirm = forms.BooleanField(label=_("Файл получен из авторизованного источника (школа / официальный экспорт)"))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._bootstrap()


@admin_required
def admin_import(request):
    form = ClassImportForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        cls = form.cleaned_data["school_class"]
        try:
            result = Importer(school=cls.school, user=request.user, school_class=cls, student=form.cleaned_data["student"]).run(
                form.cleaned_data["dataset"], form.cleaned_data["file"])
            log_action(request.user, "school.import", f"Imported {result.dataset} for {cls}: +{result.created}/{result.updated}", cls, request)
        except ImportError_ as exc:
            messages.error(request, str(exc))
    return render(request, "school/admin/import.html", {"form": form, "result": result, "datasets": DATASETS,
                                                        "history": m.SchoolSyncHistory.objects.select_related("user")[:20]})
