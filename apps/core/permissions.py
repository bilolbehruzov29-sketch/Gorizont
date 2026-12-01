"""Role-based access control primitives (server-side; templates only mirror these)."""
from functools import wraps

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from rest_framework import permissions

ADMIN, TEACHER, STUDENT = "admin", "teacher", "student"


def has_role(user, *roles):
    if not user.is_authenticated:
        return False
    if user.is_platform_admin:
        return ADMIN in roles or not roles
    return user.role in roles


def role_required(*roles):
    """View decorator: login + one of the roles (admins pass when 'admin' is listed)."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            from django.contrib.auth.views import redirect_to_login

            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not has_role(request.user, *roles):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


admin_required = role_required(ADMIN)
teacher_or_admin_required = role_required(TEACHER, ADMIN)
student_required = role_required(STUDENT)


class RoleRequiredMixin(LoginRequiredMixin):
    allowed_roles = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if self.allowed_roles and not has_role(request.user, *self.allowed_roles):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class AdminRequiredMixin(RoleRequiredMixin):
    allowed_roles = (ADMIN,)


class TeacherOrAdminMixin(RoleRequiredMixin):
    allowed_roles = (TEACHER, ADMIN)


# ---------- DRF ----------
class IsPlatformAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_platform_admin)


class IsTeacherOrAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, TEACHER, ADMIN)


class ReadOnlyOrTeacherAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return request.user.is_authenticated
        return has_role(request.user, TEACHER, ADMIN)
