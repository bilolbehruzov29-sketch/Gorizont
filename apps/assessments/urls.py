from django.urls import path

from . import views

app_name = "assessments"

urlpatterns = [
    path("assignments/", views.assignment_list, name="assignments"),
    path("assignments/new/", views.assignment_form, name="assignment_create"),
    path("assignments/<int:pk>/", views.assignment_detail, name="assignment_detail"),
    path("assignments/<int:pk>/edit/", views.assignment_form, name="assignment_edit"),
    path("assignments/<int:pk>/file/", views.assignment_attachment, name="assignment_attachment"),
    path("submissions/<int:pk>/file/", views.submission_file, name="submission_file"),
    path("submissions/<int:pk>/grade/", views.submission_grade, name="submission_grade"),
    path("exams/", views.exam_list, name="exams"),
    path("exams/new/", views.exam_form, name="exam_create"),
    path("exams/<int:pk>/", views.exam_detail, name="exam_detail"),
    path("exams/<int:pk>/edit/", views.exam_form, name="exam_edit"),
    path("exams/<int:pk>/questions/", views.exam_questions, name="exam_questions"),
    path("exams/<int:pk>/start/", views.exam_start, name="exam_start"),
    path("attempts/<int:pk>/", views.attempt_result, name="attempt_result"),
    path("attempts/<int:pk>/take/", views.attempt_take, name="attempt_take"),
    path("attempts/<int:pk>/save/", views.attempt_save, name="attempt_save"),
    path("attempts/<int:pk>/submit/", views.attempt_submit, name="attempt_submit"),
    path("attempts/<int:pk>/review/", views.attempt_review, name="attempt_review"),
    path("grades/", views.grades, name="grades"),
    path("gradebook/<slug:slug>/", views.gradebook, name="gradebook"),
]
