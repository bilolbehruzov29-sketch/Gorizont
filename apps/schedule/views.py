from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import User

from .services import COLORS, build_events, user_courses


def _parse(value, default):
    if not value:
        return default
    dt = parse_datetime(value.replace(" ", "+"))
    if dt is None:
        return default
    return dt if timezone.is_aware(dt) else timezone.make_aware(dt)


@login_required
def calendar(request):
    teachers = User.objects.filter(role="teacher") if request.user.is_platform_admin else None
    return render(request, "schedule/calendar.html", {"courses": user_courses(request.user), "teachers": teachers, "colors": COLORS})


@login_required
def events(request):
    now = timezone.now()
    start = _parse(request.GET.get("start"), now - timedelta(days=7))
    end = _parse(request.GET.get("end"), now + timedelta(days=35))
    if end - start > timedelta(days=100):
        end = start + timedelta(days=100)
    return JsonResponse(build_events(request.user, start, end, request.GET.get("course"), request.GET.get("teacher")), safe=False)
