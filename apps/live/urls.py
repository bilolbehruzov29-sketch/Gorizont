from django.urls import path

from . import views

app_name = "live"
urlpatterns = [
    path("", views.class_list, name="list"),
    path("new/", views.class_form, name="create"),
    path("<int:pk>/", views.class_detail, name="detail"),
    path("<int:pk>/edit/", views.class_form, name="edit"),
    path("<int:pk>/start/", views.class_start, name="start"),
    path("<int:pk>/end/", views.class_end, name="end"),
    path("<int:pk>/cancel/", views.class_cancel, name="cancel"),
    path("<int:pk>/room/", views.room, name="room"),
    path("<int:pk>/recording/", views.recording_upload, name="recording_upload"),
    path("recordings/<int:pk>/", views.recording_download, name="recording_download"),
]
