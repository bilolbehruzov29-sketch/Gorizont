from django.urls import path

from .consumers import LiveClassConsumer

websocket_urlpatterns = [path("ws/live/<int:pk>/", LiveClassConsumer.as_asgi())]
