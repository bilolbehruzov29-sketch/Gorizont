from django.db import migrations, models


def rename(apps, schema_editor):
    PS = apps.get_model("core", "PlatformSettings")
    PS.objects.filter(site_name="EDUVERSE").update(site_name="Горизонт")
    PS.objects.filter(tagline="Learn Smarter. Learn Without Limits.").update(tagline="Учись без границ")


def back(apps, schema_editor):
    PS = apps.get_model("core", "PlatformSettings")
    PS.objects.filter(site_name="Горизонт").update(site_name="EDUVERSE")
    PS.objects.filter(tagline="Учись без границ").update(tagline="Learn Smarter. Learn Without Limits.")


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [
        migrations.AlterField("platformsettings", "site_name", models.CharField(default="Горизонт", max_length=100)),
        migrations.AlterField("platformsettings", "tagline", models.CharField(default="Учись без границ", max_length=200)),
        migrations.RunPython(rename, back),
    ]
