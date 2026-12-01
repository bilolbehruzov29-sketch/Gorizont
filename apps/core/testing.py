"""Shared factories for tests."""
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.courses.models import Course, CourseCategory, CourseEnrollment, Lesson


def make_user(username, role="student", password="Passw0rd!x", **kw):
    return User.objects.create_user(username=username, email=f"{username}@t.local", password=password, role=role, **kw)


def make_course(teacher, title="Course", **kw):
    cat, _ = CourseCategory.objects.get_or_create(name="Cat")
    defaults = dict(description="d", category=cat, teacher=teacher, max_students=5, status="open", enrollment_mode="auto")
    defaults.update(kw)
    course = Course.objects.create(title=title, **defaults)
    Lesson.objects.create(course=course, title="L1", content="Lesson one content", order=1)
    Lesson.objects.create(course=course, title="L2", content="Lesson two content", order=2)
    return course


def enroll(course, student, status="approved", group=None):
    return CourseEnrollment.objects.create(course=course, student=student, status=status, group=group)


def soon(minutes=30):
    return timezone.now() + timedelta(minutes=minutes)
