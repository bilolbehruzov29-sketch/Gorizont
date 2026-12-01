from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import Achievement, Certificate
from .services import evaluate_achievements


@login_required
def achievements(request):
    user = request.user
    evaluate_achievements(user)
    owned = {ua.achievement_id: ua for ua in user.achievements.all()}
    from apps.accounts.models import StudentProfile

    leaderboard = StudentProfile.objects.select_related("user").filter(user__is_active=True).order_by("-xp")[:10]
    return render(request, "gamification/achievements.html", {
        "items": [(a, owned.get(a.pk)) for a in Achievement.objects.all()], "leaderboard": leaderboard,
        "profile": getattr(user, "student_profile", None)})


@login_required
def certificates(request):
    qs = Certificate.objects.select_related("course", "student")
    if not request.user.is_platform_admin:
        qs = qs.filter(student=request.user) if request.user.is_student else qs.filter(course__teacher=request.user)
    return render(request, "gamification/certificates.html", {"certificates": qs})


def certificate(request, serial):
    """Public verification page: anyone with the serial can verify authenticity."""
    cert = get_object_or_404(Certificate.objects.select_related("course", "student", "course__teacher"), serial=serial)
    return render(request, "gamification/certificate.html", {"cert": cert})
