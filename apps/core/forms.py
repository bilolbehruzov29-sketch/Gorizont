from django import forms

from apps.accounts.forms import BootstrapMixin

from .models import PlatformSettings


class PlatformSettingsForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = PlatformSettings
        exclude = ("updated_at",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()
