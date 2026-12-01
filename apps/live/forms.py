from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.forms import BootstrapMixin
from apps.assessments.forms import DateTimeInput, managed_courses
from apps.courses.models import Lesson, StudyGroup

from .models import LiveClass


class LiveClassForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = LiveClass
        fields = ("course", "group", "lesson", "title", "description", "scheduled_start", "duration_minutes", "recording_allowed", "students_can_draw")
        widgets = {"scheduled_start": DateTimeInput(), "description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        courses = managed_courses(user)
        self.fields["course"].queryset = courses
        self.fields["group"].queryset = StudyGroup.objects.filter(course__in=courses).select_related("course")
        self.fields["group"].label_from_instance = lambda g: f"{g.course.title} — {g.name}"
        self.fields["group"].required = False
        self.fields["group"].empty_label = _("Все ученики курса")
        self.fields["lesson"].queryset = Lesson.objects.filter(course__in=courses).select_related("course")
        self.fields["lesson"].label_from_instance = lambda lesson: f"{lesson.course.title} — {lesson.title}"
        self.fields["lesson"].required = False
        self._bootstrap()

    def clean(self):
        data = super().clean()
        course = data.get("course")
        for name in ("group", "lesson"):
            obj = data.get(name)
            if obj and course and obj.course_id != course.id:
                self.add_error(name, _("Должно относиться к выбранному курсу."))
        start = data.get("scheduled_start")
        if start and not self.instance.pk and start < timezone.now() - timezone.timedelta(minutes=5):
            self.add_error("scheduled_start", _("Время занятия уже прошло."))
        return data
