from django.urls import path

from . import admin_views, views

app_name = "school"

urlpatterns = [
    path("school/", views.overview, name="home"),
    path("school/overview/", views.overview, name="overview"),
    path("school/setup/", views.setup, name="setup"),
    path("school/grades/", views.grades, name="grades"),
    path("school/grades/<int:pk>/delete/", views.grade_delete, name="grade_delete"),
    path("school/homework/", views.homework, name="homework"),
    path("school/homework/new/", views.homework_create, name="homework_create"),
    path("school/homework/<int:pk>/", views.homework_detail, name="homework_detail"),
    path("school/homework/<int:pk>/delete/", views.homework_delete, name="homework_delete"),
    path("school/homework/<int:pk>/file/<str:kind>/", views.homework_file, name="homework_file"),
    path("school/timetable/", views.timetable, name="timetable"),
    path("school/attendance/", views.attendance, name="attendance"),
    path("school/attendance/take/", views.attendance_take, name="attendance_take"),
    path("school/journal/", views.journal, name="journal"),
    path("school/subjects/", views.subjects, name="subjects"),
    path("school/subjects/<int:pk>/", views.subject_detail, name="subject"),
    path("school/library/", views.library, name="library"),
    path("school/textbooks/<int:pk>/", views.textbook, name="textbook"),
    path("school/exams/", views.exams, name="exams"),
    path("school/teachers/", views.teachers, name="teachers"),
    path("school/announcements/", views.announcements, name="announcements"),
    path("settings/integrations/edonish/", views.edonish_page, name="edonish"),
    path("settings/integrations/edonish/callback/", views.edonish_callback, name="edonish_callback"),
    path("settings/integrations/edonish/<str:action>/", views.edonish_action, name="edonish_action"),
    path("school/import/template/<str:dataset>.csv", views.import_template, name="import_template"),
    # administration
    path("school/manage/home/", admin_views.admin_home, name="admin_home"),
    path("school/manage/textbooks-review/", admin_views.admin_textbooks, name="admin_textbooks"),
    path("school/manage/integrations/", admin_views.admin_integrations, name="admin_integrations"),
    path("school/manage/import/", admin_views.admin_import, name="admin_import"),
    path("school/manage/<str:key>/", admin_views.admin_list, name="admin_list"),
    path("school/manage/<str:key>/new/", admin_views.admin_form, name="admin_create"),
    path("school/manage/<str:key>/<int:pk>/", admin_views.admin_form, name="admin_edit"),
    path("school/manage/<str:key>/<int:pk>/delete/", admin_views.admin_delete, name="admin_delete"),
]
