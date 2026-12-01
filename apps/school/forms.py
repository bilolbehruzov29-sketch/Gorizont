from django import forms
from django.utils.translation import gettext_lazy as _

from apps.accounts.forms import BootstrapMixin
from apps.assessments.forms import DateTimeInput  # noqa: F401
from apps.courses.forms import DateInput

from .integrations.importers import DATASETS
from .models import (HomeworkProgress, SchoolAnnouncement, SchoolAttendance, SchoolClass, SchoolExam, SchoolGrade,
                     SchoolHomework, SchoolSubject, TimetableEntry)


class TimeInput(forms.TimeInput):
    input_type = "time"

    def __init__(self, **kw):
        super().__init__(format="%H:%M", **kw)


class _B(BootstrapMixin):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._bootstrap()


class SchoolSetupForm(_B, forms.Form):
    school_class = forms.ModelChoiceField(label=_("Школа и класс"), queryset=SchoolClass.objects.filter(school__is_active=True).select_related("school"))
    confirm = forms.BooleanField(label=_("Подтверждаю, что учусь в этой школе и классе"))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["school_class"].label_from_instance = lambda c: f"{c.school.name} — {c.grade}{c.letter} ({c.academic_year}, {c.get_language_display()})"


class SubjectScopedForm(_B, forms.ModelForm):
    """Forms whose subject choices are limited to the student's / teacher's subjects."""

    def __init__(self, *a, subjects=None, **kw):
        super().__init__(*a, **kw)
        if "subject" in self.fields and subjects is not None:
            self.fields["subject"].queryset = subjects


class PersonalGradeForm(SubjectScopedForm):
    class Meta:
        model = SchoolGrade
        fields = ("subject", "value", "scale_max", "date", "kind", "comment")
        widgets = {"date": DateInput()}

    def clean(self):
        d = super().clean()
        if d.get("value") is not None and d.get("scale_max") and d["value"] > d["scale_max"]:
            self.add_error("value", _("Оценка больше максимума шкалы."))
        return d


class HomeworkForm(SubjectScopedForm):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if "kind" in self.fields:
            self.fields["kind"].required = False

    class Meta:
        model = SchoolHomework
        fields = ("subject", "kind", "title", "description", "issue_date", "due_date", "attachment")
        widgets = {"issue_date": DateInput(), "due_date": DateInput(), "description": forms.Textarea(attrs={"rows": 4})}

    def clean_kind(self):
        return self.cleaned_data.get("kind") or SchoolHomework.Kind.HOMEWORK

    def clean(self):
        d = super().clean()
        if d.get("issue_date") and d.get("due_date") and d["due_date"] < d["issue_date"]:
            self.add_error("due_date", _("Срок раньше даты выдачи."))
        return d


class TeacherHomeworkForm(HomeworkForm):
    pair = forms.ChoiceField(label=_("Класс и предмет"))

    class Meta(HomeworkForm.Meta):
        fields = ("kind", "title", "description", "issue_date", "due_date", "attachment")

    def __init__(self, *a, pairs=(), **kw):
        super().__init__(*a, **kw)
        self.fields["pair"].choices = [(f"{p.school_class_id}:{p.subject_id}", f"{p.school_class} — {p.subject}") for p in pairs]
        self.order_fields(["pair"])
        self._bootstrap()


class ProgressForm(_B, forms.ModelForm):
    class Meta:
        model = HomeworkProgress
        fields = ("status", "answer", "work_file", "note")
        widgets = {"note": forms.Textarea(attrs={"rows": 2}), "answer": forms.Textarea(attrs={"rows": 4})}


class TimetableEntryForm(SubjectScopedForm):
    class Meta:
        model = TimetableEntry
        fields = ("subject", "weekday", "lesson_number", "start_time", "end_time", "room")
        widgets = {"start_time": TimeInput(), "end_time": TimeInput()}


class AttendanceForm(SubjectScopedForm):
    class Meta:
        model = SchoolAttendance
        fields = ("date", "subject", "lesson_number", "status", "minutes_late", "note")
        widgets = {"date": DateInput()}


class ExamForm(SubjectScopedForm):
    class Meta:
        model = SchoolExam
        fields = ("subject", "title", "date", "start_time", "room", "description")
        widgets = {"date": DateInput(), "start_time": TimeInput(), "description": forms.Textarea(attrs={"rows": 2})}


class AnnouncementForm(_B, forms.ModelForm):
    class Meta:
        model = SchoolAnnouncement
        fields = ("school_class", "title", "body")
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, classes=None, **kw):
        super().__init__(*a, **kw)
        self.fields["school_class"].queryset = classes
        self.fields["school_class"].required = True


class FileImportForm(_B, forms.Form):
    dataset = forms.ChoiceField(label=_("Что импортировать"), choices=[(k, v["label"]) for k, v in DATASETS.items()])
    file = forms.FileField(label=_("CSV-файл (UTF-8)"))
    confirm = forms.BooleanField(label=_("Это мои данные из авторизованного источника (официальный экспорт, документ школы)"))


class SubjectFilterForm(forms.Form):
    subject = forms.ModelChoiceField(queryset=SchoolSubject.objects.none(), required=False)


class CheckWorkForm(_B, forms.Form):
    student = forms.IntegerField(widget=forms.HiddenInput)
    value = forms.TypedChoiceField(label=_("Оценка"), coerce=int, choices=[(5, "5"), (4, "4"), (3, "3"), (2, "2")], required=False, empty_value=None)
    comment = forms.CharField(label=_("Комментарий"), max_length=500, required=False)
