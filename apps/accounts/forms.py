from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from .models import StudentProfile, TeacherProfile, User


class BootstrapMixin:
    def _bootstrap(self):
        for field in self.fields.values():
            w = field.widget
            if isinstance(w, (forms.CheckboxInput,)):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")


class LoginForm(BootstrapMixin, AuthenticationForm):
    username = forms.CharField(label=_("Email или логин"), max_length=254)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean(self):
        from . import security
        from .audit import log_action

        username = self.cleaned_data.get("username")
        if security.is_locked(self.request, username):
            raise forms.ValidationError(_("Слишком много неудачных попыток входа. Попробуйте через 15 минут."), code="locked")
        try:
            data = super().clean()
            security.reset(self.request, username)
            return data
        except forms.ValidationError:
            security.register_failure(self.request, username)
            log_action(None, "auth.login_failed", f"Failed login for '{(username or '')[:60]}'", request=self.request)
            username, password = self.cleaned_data.get("username"), self.cleaned_data.get("password")
            user = User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username)).first()
            if user and not user.is_active and user.check_password(password or ""):
                raise forms.ValidationError(
                    _("Аккаунт заблокирован администратором. %(reason)s"),
                    params={"reason": user.blocked_reason}, code="blocked",
                )
            raise


class RegistrationForm(BootstrapMixin, UserCreationForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "username", "email", "preferred_language")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self._bootstrap()

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("Пользователь с таким email уже существует."))
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.STUDENT  # self-registration never grants elevated roles
        if commit:
            user.save()
        return user


class ProfileForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone", "preferred_language", "avatar", "bio")
        widgets = {"bio": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Этот email уже используется."))
        return email


class StudentProfileForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = StudentProfile
        fields = ("grade_level", "parent_contact", "learning_goals")
        widgets = {"learning_goals": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class TeacherProfileForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = TeacherProfile
        fields = ("specialization", "qualification", "experience_years", "subjects")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class AdminUserForm(BootstrapMixin, forms.ModelForm):
    password = forms.CharField(
        label=_("Пароль"), required=False, widget=forms.PasswordInput(render_value=False),
        help_text=_("Оставьте пустым, чтобы не менять (для нового пользователя — обязательно)."),
    )

    class Meta:
        model = User
        fields = ("first_name", "last_name", "username", "email", "role", "phone", "preferred_language", "is_active", "blocked_reason")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Этот email уже используется."))
        return email

    def clean(self):
        data = super().clean()
        if not self.instance.pk and not data.get("password"):
            self.add_error("password", _("Укажите пароль для нового пользователя."))
        if data.get("password"):
            from django.contrib.auth.password_validation import validate_password

            try:
                validate_password(data["password"], self.instance)
            except forms.ValidationError as e:
                self.add_error("password", e)
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        user.is_staff = user.role == User.Role.ADMIN
        if commit:
            user.save()
        return user
