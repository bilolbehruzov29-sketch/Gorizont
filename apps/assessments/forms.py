from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.accounts.forms import BootstrapMixin
from apps.courses.models import Course, StudyGroup

from .models import Assignment, AssignmentSubmission, Exam, Grade, Question


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


def managed_courses(user):
    if user.is_platform_admin:
        return Course.objects.all()
    return Course.objects.filter(Q(teacher=user) | Q(assistants=user)).distinct()


class _CourseScopedForm(BootstrapMixin, forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        courses = managed_courses(user)
        self.fields["course"].queryset = courses
        self.fields["groups"].queryset = StudyGroup.objects.filter(course__in=courses).select_related("course")
        self.fields["groups"].label_from_instance = lambda g: f"{g.course.title} — {g.name}"
        self.fields["groups"].required = False
        self._bootstrap()

    def clean(self):
        data = super().clean()
        course, groups = data.get("course"), data.get("groups")
        if course and groups and any(g.course_id != course.id for g in groups):
            self.add_error("groups", _("Группы должны принадлежать выбранному курсу."))
        return data


class AssignmentForm(_CourseScopedForm):
    class Meta:
        model = Assignment
        fields = ("course", "lesson", "groups", "title", "description", "attachment", "due_date", "max_score", "allow_late", "is_published")
        widgets = {"description": forms.Textarea(attrs={"rows": 6}), "due_date": DateTimeInput(), "groups": forms.SelectMultiple(attrs={"size": 4})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        from apps.courses.models import Lesson

        self.fields["lesson"].queryset = Lesson.objects.filter(course__in=self.fields["course"].queryset).select_related("course")
        self.fields["lesson"].label_from_instance = lambda lesson: f"{lesson.course.title} — {lesson.title}"
        self.fields["lesson"].required = False

    def clean(self):
        data = super().clean()
        if data.get("lesson") and data.get("course") and data["lesson"].course_id != data["course"].id:
            self.add_error("lesson", _("Урок должен принадлежать выбранному курсу."))
        return data


class SubmissionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = AssignmentSubmission
        fields = ("text", "file")
        widgets = {"text": forms.Textarea(attrs={"rows": 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class GradeSubmissionForm(BootstrapMixin, forms.Form):
    score = forms.IntegerField(label=_("Балл"), min_value=0, required=False)
    feedback = forms.CharField(label=_("Комментарий ученику"), widget=forms.Textarea(attrs={"rows": 4}), required=False)
    action = forms.ChoiceField(choices=(("grade", "grade"), ("return", "return")), widget=forms.HiddenInput, initial="grade")

    def __init__(self, *args, max_score=100, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["score"].max_value = max_score
        self.fields["score"].widget.attrs["max"] = max_score
        self._bootstrap()

    def clean(self):
        data = super().clean()
        if data.get("action") == "grade" and data.get("score") is None:
            self.add_error("score", _("Укажите балл."))
        return data


class ExamForm(_CourseScopedForm):
    class Meta:
        model = Exam
        fields = ("course", "groups", "title", "description", "time_limit_minutes", "available_from", "available_until",
                  "max_attempts", "pass_percent", "show_correct_answers", "is_published")
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "available_from": DateTimeInput(), "available_until": DateTimeInput(),
                   "groups": forms.SelectMultiple(attrs={"size": 4})}

    def clean(self):
        data = super().clean()
        if data.get("available_until") and data.get("available_from") and data["available_until"] <= data["available_from"]:
            self.add_error("available_until", _("Должно быть позже даты начала."))
        return data


class QuestionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Question
        fields = ("text", "kind", "points", "order", "reference_answer", "explanation")
        widgets = {"text": forms.Textarea(attrs={"rows": 2}), "explanation": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class ManualGradeForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Grade
        fields = ("student", "title", "score", "max_score", "comment")

    def __init__(self, *args, course=None, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.accounts.models import User

        self.fields["student"].queryset = User.objects.filter(enrollments__course=course, enrollments__status__in=("approved", "completed")).distinct()
        self._bootstrap()

    def clean(self):
        data = super().clean()
        if data.get("score") is not None and data.get("max_score") and data["score"] > data["max_score"]:
            self.add_error("score", _("Балл больше максимального."))
        return data
