from django import template
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def status_badge(value, label=None):
    return format_html('<span class="ev-status st-{}">{}</span>', value, label or value)


@register.simple_tag
def avatar(user, size=""):
    cls = f"ev-avatar {('ev-avatar-' + size) if size else ''}"
    if getattr(user, "avatar", None):
        return format_html('<img src="{}" class="{}" alt="">', user.avatar.url, cls)
    return format_html('<span class="{}">{}</span>', cls, getattr(user, "initials", "?"))


@register.filter
def has_role(user, roles):
    from apps.core.permissions import has_role as _has_role

    return _has_role(user, *[r.strip() for r in roles.split(",")])


@register.filter
def can_manage(course, user):
    return course.can_manage(user)


@register.simple_tag(takes_context=True)
def active(context, *prefixes):
    path = context["request"].path
    return "active" if any(path.startswith(p) for p in prefixes) else ""


@register.filter
def get_item(d, key):
    return d.get(key) if hasattr(d, "get") else None


@register.filter
def percent_of(value, total):
    try:
        return round(float(value) * 100 / float(total)) if float(total) else 0
    except (TypeError, ValueError):
        return 0


SOURCE_ICONS = {"edonish": "bi-arrow-repeat", "school": "bi-building", "import": "bi-file-earmark-arrow-up", "manual": "bi-pencil"}


@register.simple_tag
def source_badge(obj):
    """Provenance label for SCHOOL records: eDonish / school / file import / manual."""
    src = getattr(obj, "source", "manual")
    return format_html('<span class="ev-source src-{}" title="{}"><i class="bi {}"></i>{}</span>', src, obj.get_source_display(),
                       SOURCE_ICONS.get(src, "bi-dot"), obj.get_source_display())


@register.simple_tag
def grade_badge(value, scale_max=5):
    from apps.school.services import grade_class

    return format_html('<span class="ev-grade {}">{}</span>', grade_class(value, scale_max), format(value.normalize(), "f") if hasattr(value, "normalize") else value)
