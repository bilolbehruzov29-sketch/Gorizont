from django.urls import path

from . import views

app_name = "courses"

urlpatterns = [
    path("explore/", views.explore, name="explore"),
    path("catalog/", views.catalog, name="catalog"),
    path("my/", views.my_courses, name="my"),
    path("favorites/", views.favorites, name="favorites"),
    path("new/", views.course_create, name="create"),
    path("materials/<int:pk>/download/", views.material_download, name="material_download"),
    path("<slug:slug>/", views.detail, name="detail"),
    path("<slug:slug>/enroll/", views.enroll, name="enroll"),
    path("<slug:slug>/cancel/", views.cancel_enrollment, name="cancel"),
    path("<slug:slug>/favorite/", views.toggle_favorite, name="favorite"),
    path("<slug:slug>/lessons/<int:pk>/", views.lesson_detail, name="lesson"),
    path("<slug:slug>/lessons/<int:pk>/complete/", views.lesson_complete, name="lesson_complete"),
    path("<slug:slug>/manage/", views.course_edit, name="edit"),
    path("<slug:slug>/manage/delete/", views.course_delete, name="delete"),
    path("<slug:slug>/manage/lessons/", views.manage_lessons, name="manage_lessons"),
    path("<slug:slug>/manage/lessons/new/", views.lesson_form, name="lesson_create"),
    path("<slug:slug>/manage/lessons/<int:pk>/", views.lesson_form, name="lesson_edit"),
    path("<slug:slug>/manage/lessons/<int:pk>/delete/", views.lesson_delete, name="lesson_delete"),
    path("<slug:slug>/manage/lessons/<int:pk>/materials/", views.material_add, name="material_add"),
    path("<slug:slug>/manage/materials/<int:pk>/delete/", views.material_delete, name="material_delete"),
    path("<slug:slug>/manage/students/", views.manage_students, name="manage_students"),
    path("<slug:slug>/manage/groups/", views.manage_groups, name="manage_groups"),
    path("<slug:slug>/manage/schedule/", views.manage_schedule, name="manage_schedule"),
    path("<slug:slug>/manage/announcements/", views.manage_announcements, name="manage_announcements"),
]
