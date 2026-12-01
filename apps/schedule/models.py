from django.db import models
from django.utils.translation import gettext_lazy as _


class CourseScheduleSlot(models.Model):
    """Recurring weekly slot of a course (e.g. Mon 18:00-19:30)."""

    class Weekday(models.IntegerChoices):
        MON = 0, _("Понедельник")
        TUE = 1, _("Вторник")
        WED = 2, _("Среда")
        THU = 3, _("Четверг")
        FRI = 4, _("Пятница")
        SAT = 5, _("Суббота")
        SUN = 6, _("Воскресенье")

    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="schedule_slots")
    group = models.ForeignKey("courses.StudyGroup", null=True, blank=True, on_delete=models.CASCADE, related_name="schedule_slots")
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    location = models.CharField(_("Место / формат"), max_length=120, default="Online")

    class Meta:
        ordering = ["weekday", "start_time"]

    def __str__(self):
        return f"{self.course}: {self.get_weekday_display()} {self.start_time:%H:%M}"
