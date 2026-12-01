from django.contrib import admin

from .models import CourseCategory, Course, StudyGroup, CourseEnrollment, Lesson, LessonMaterial, LearningProgress, FavoriteCourse

admin.site.register(CourseCategory)
admin.site.register(Course)
admin.site.register(StudyGroup)
admin.site.register(CourseEnrollment)
admin.site.register(Lesson)
admin.site.register(LessonMaterial)
admin.site.register(LearningProgress)
admin.site.register(FavoriteCourse)
