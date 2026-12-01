from django.urls import path

from . import views

app_name = "schedule"
urlpatterns = [
    path("", views.calendar, name="calendar"),
    path("events/", views.events, name="events"),
]
