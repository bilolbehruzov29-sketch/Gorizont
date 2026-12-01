from django import forms
from django.utils.translation import gettext_lazy as _

from apps.accounts.forms import BootstrapMixin
from apps.accounts.models import User
from apps.notifications.models import Announcement
from apps.schedule.models import CourseScheduleSlot

from .models import Course, CourseCategory, Lesson, LessonMaterial, StudyGroup


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class CourseForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Course
        fields = (
            "title", "short_description", "description", "category", "teacher", "cover", "level", "language",
            "duration_weeks", "schedule_text", "max_students", "status", "enrollment_mode",
            "start_date", "end_date", "is_published", "learning_outcomes", "requirements", "price", "currency",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 6}),
            "learning_outcomes": forms.Textarea(attrs={"rows": 4}),
            "requirements": forms.Textarea(attrs={"rows": 2}),
            "start_date": DateInput(), "end_date": DateInput(),
            "language": forms.Select(choices=User.Language.choices),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teacher"].queryset = User.objects.filter(role="teacher", is_active=True)
        if user is not None and not user.is_platform_admin:
            # Teachers always own the courses they create; only admins reassign.
            del self.fields["teacher"]
        self._bootstrap()

    def clean(self):
        data = super().clean()
        if data.get("start_date") and data.get("end_date") and data["end_date"] < data["start_date"]:
            self.add_error("end_date", _("Дата окончания раньше даты начала."))
        return data


class CategoryForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = CourseCategory
        fields = ("name", "description", "icon", "color")
        widgets = {"color": forms.TextInput(attrs={"type": "color"}), "description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class LessonForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Lesson
        fields = ("title", "order", "summary", "content", "video_url", "duration_minutes", "is_published")
        widgets = {"content": forms.Textarea(attrs={"rows": 12})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean_video_url(self):
        from apps.ai_tutor.youtube import extract_video_id

        url = self.cleaned_data.get("video_url")
        if url and not extract_video_id(url):
            raise forms.ValidationError(_("Укажите ссылку на видео YouTube."))
        return url


class MaterialForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = LessonMaterial
        fields = ("title", "kind", "file", "url")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean(self):
        data = super().clean()
        if not data.get("file") and not data.get("url"):
            raise forms.ValidationError(_("Прикрепите файл или укажите ссылку."))
        return data


class StudyGroupForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = StudyGroup
        fields = ("name", "description")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class ScheduleSlotForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = CourseScheduleSlot
        fields = ("weekday", "start_time", "end_time", "group", "location")
        widgets = {"start_time": forms.TimeInput(attrs={"type": "time"}), "end_time": forms.TimeInput(attrs={"type": "time"})}

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group"].queryset = course.groups.all() if course else StudyGroup.objects.none()
        self._bootstrap()

    def clean(self):
        data = super().clean()
        if data.get("start_time") and data.get("end_time") and data["end_time"] <= data["start_time"]:
            self.add_error("end_time", _("Время окончания должно быть позже начала."))
        return data


class AnnouncementForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ("title", "body", "group")
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group"].queryset = course.groups.all() if course else StudyGroup.objects.none()
        self.fields["group"].required = False
        self.fields["group"].empty_label = _("Все ученики курса")
        self._bootstrap()


class AddStudentForm(BootstrapMixin, forms.Form):
    student = forms.ModelChoiceField(queryset=User.objects.none(), label=_("Ученик"))
    group = forms.ModelChoiceField(queryset=StudyGroup.objects.none(), required=False, label=_("Группа"))

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        enrolled = course.enrollments.filter(status__in=("approved", "completed")).values_list("student_id", flat=True)
        self.fields["student"].queryset = User.objects.filter(role="student", is_active=True).exclude(id__in=enrolled)
        self.fields["group"].queryset = course.groups.all()
        self._bootstrap()
