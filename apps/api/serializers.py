from rest_framework import serializers

from apps.accounts.models import User
from apps.assessments.models import Assignment, AssignmentSubmission, Grade
from apps.courses.models import Course, CourseCategory, CourseEnrollment, Lesson
from apps.live.models import LiveClass
from apps.notifications.models import Notification


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username", "email", "first_name", "last_name", "role", "preferred_language", "is_active", "date_joined")
        read_only_fields = ("date_joined",)


class PublicUserSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="display_name", read_only=True)

    class Meta:
        model = User
        fields = ("id", "name", "role")


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseCategory
        fields = ("id", "name", "slug", "icon", "color")


class CourseSerializer(serializers.ModelSerializer):
    teacher = PublicUserSerializer(read_only=True)
    category_detail = CategorySerializer(source="category", read_only=True)
    lessons_count = serializers.IntegerField(read_only=True)
    seats_left = serializers.IntegerField(read_only=True)

    class Meta:
        model = Course
        fields = ("id", "slug", "title", "short_description", "description", "category", "category_detail", "teacher", "level",
                  "language", "duration_weeks", "schedule_text", "max_students", "status", "enrollment_mode", "start_date",
                  "end_date", "is_published", "lessons_count", "seats_left", "created_at")
        read_only_fields = ("slug", "created_at")


class EnrollmentSerializer(serializers.ModelSerializer):
    student = PublicUserSerializer(read_only=True)
    course_title = serializers.CharField(source="course.title", read_only=True)
    progress = serializers.SerializerMethodField()

    class Meta:
        model = CourseEnrollment
        fields = ("id", "course", "course_title", "student", "group", "status", "requested_at", "decided_at", "progress")

    def get_progress(self, obj):
        return obj.progress_percent() if obj.is_active else 0


class LessonSerializer(serializers.ModelSerializer):
    class Meta:
        model = Lesson
        fields = ("id", "course", "title", "order", "summary", "content", "video_url", "duration_minutes", "is_published")


class AssignmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Assignment
        fields = ("id", "course", "lesson", "title", "description", "due_date", "max_score", "allow_late", "is_published")


class SubmissionSerializer(serializers.ModelSerializer):
    student = PublicUserSerializer(read_only=True)

    class Meta:
        model = AssignmentSubmission
        fields = ("id", "assignment", "student", "text", "status", "is_late", "submitted_at", "score", "feedback", "graded_at")
        read_only_fields = ("status", "is_late", "submitted_at", "score", "feedback", "graded_at")


class GradeSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)

    class Meta:
        model = Grade
        fields = ("id", "student", "course", "course_title", "title", "source", "score", "max_score", "comment", "created_at")


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "kind", "title", "body", "url", "is_read", "created_at")
        read_only_fields = ("kind", "title", "body", "url", "created_at")


class LiveClassSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)

    class Meta:
        model = LiveClass
        fields = ("id", "course", "course_title", "group", "title", "description", "scheduled_start", "duration_minutes", "status", "teacher")
        read_only_fields = ("status", "teacher")
