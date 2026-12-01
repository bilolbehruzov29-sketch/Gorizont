from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.translation import gettext as _

from apps.core.models import PlatformSettings

from .audit import log_action
from .forms import LoginForm, ProfileForm, RegistrationForm, StudentProfileForm, TeacherProfileForm
from .models import User


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(self.request.user, "auth.login", f"{self.request.user} logged in", self.request.user, self.request)
        return response


def register(request):
    settings_obj = PlatformSettings.load()
    if not settings_obj.allow_self_registration:
        return render(request, "accounts/registration_closed.html", status=403)
    if request.user.is_authenticated:
        return redirect("core:dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log_action(user, "auth.register", f"New student registered: {user}", user, request)
        login(request, user, backend="apps.accounts.backends.EmailOrUsernameBackend")
        messages.success(request, _("Добро пожаловать в «Горизонт»!"))
        return redirect("core:dashboard")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    user = request.user
    extra_form_cls = StudentProfileForm if user.is_student else TeacherProfileForm if user.is_teacher else None
    extra_instance = getattr(user, "student_profile", None) if user.is_student else getattr(user, "teacher_profile", None)
    form = ProfileForm(request.POST or None, request.FILES or None, instance=user)
    extra = extra_form_cls(request.POST or None, instance=extra_instance, prefix="p") if extra_form_cls else None
    if request.method == "POST" and form.is_valid() and (extra is None or extra.is_valid()):
        form.save()
        if extra:
            extra.save()
        messages.success(request, _("Профиль обновлён."))
        response = redirect("accounts:profile")
        response.delete_cookie("django_language")
        return response
    return render(request, "accounts/profile.html", {"form": form, "extra": extra})


@login_required
def public_profile(request, username):
    person = get_object_or_404(User, username=username, is_active=True)
    viewer = request.user
    if not (viewer.is_platform_admin or viewer == person or person.is_teacher or viewer.is_teacher):
        raise PermissionDenied
    courses = person.taught_courses.filter(is_published=True) if person.is_teacher else None
    return render(request, "accounts/public_profile.html", {"person": person, "courses": courses})


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        messages.success(self.request, _("Пароль изменён."))
        log_action(self.request.user, "auth.password_change", "Password changed", self.request.user, self.request)
        return super().form_valid(form)
