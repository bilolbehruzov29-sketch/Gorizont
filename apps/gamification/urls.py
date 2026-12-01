from django.urls import path

from . import views

app_name = "gamification"
urlpatterns = [
    path("achievements/", views.achievements, name="achievements"),
    path("certificates/", views.certificates, name="certificates"),
    path("certificates/<uuid:serial>/", views.certificate, name="certificate"),
]
