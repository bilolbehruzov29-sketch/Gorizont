from django import forms
from django.db.models import Q

from apps.accounts.forms import BootstrapMixin
from apps.courses.models import Course

from .models import LibraryItem


class LibraryItemForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = LibraryItem
        fields = ("title", "description", "file", "category", "course", "visibility")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and not user.is_platform_admin:
            self.fields["course"].queryset = Course.objects.filter(Q(teacher=user) | Q(assistants=user)).distinct()
        self.fields["course"].required = False
        self._bootstrap()

    def clean(self):
        data = super().clean()
        if data.get("visibility") == LibraryItem.Visibility.COURSE and not data.get("course"):
            self.add_error("course", "Выберите курс для доступа «только участники курса».")
        return data


class DigitalBookForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        from .models import DigitalBook

        model = DigitalBook
        fields = ("title", "author", "category", "description", "language", "level", "publisher", "year", "pages", "cover", "pdf",
                  "license", "source_url", "is_published")
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._bootstrap()

    def clean_pdf(self):
        f = self.cleaned_data.get("pdf")
        if f and not f.name.lower().endswith(".pdf"):
            raise forms.ValidationError("Нужен PDF-файл.")
        return f

    def clean(self):
        d = super().clean()
        if d.get("license") == "permission" and not d.get("source_url"):
            self.add_error("source_url", "Укажите источник или документ с разрешением правообладателя.")
        return d
