from django.urls import path

from . import views

app_name = "ai_tutor"
urlpatterns = [
    path("teacher/", views.teacher, name="teacher"),
    path("teacher/c/<int:pk>/", views.teacher, name="teacher_conversation"),
    path("teacher/c/<int:pk>/delete/", views.conversation_delete, name="conversation_delete"),
    path("teacher/send/", views.teacher_send, name="teacher_send"),
    path("teacher/attachments/<int:pk>/", views.attachment_file, name="attachment"),
    path("teacher/messages/<int:pk>/to-exam/", views.quiz_to_exam, name="quiz_to_exam"),
    path("recommendations/", views.recommendations, name="recommendations"),
    path("videos/", views.videos, name="videos"),
    path("video/<str:youtube_id>/", views.video, name="video"),
    path("video/<str:youtube_id>/tracks/", views.video_tracks, name="video_tracks"),
    path("video/<str:youtube_id>/tracks/<int:pk>/", views.track_cues, name="track_cues"),
    path("video/<str:youtube_id>/translate/", views.translate, name="translate"),
    path("video/<str:youtube_id>/fetch-captions/", views.fetch_captions, name="fetch_captions"),
    path("video/<str:youtube_id>/upload-subtitles/", views.upload_subtitles, name="upload_subtitles"),
    path("video/<str:youtube_id>/stt/", views.speech_to_text, name="stt"),
    path("video/<str:youtube_id>/progress/", views.video_progress, name="video_progress"),
    path("video/<str:youtube_id>/explain/", views.video_explain, name="video_explain"),
]
