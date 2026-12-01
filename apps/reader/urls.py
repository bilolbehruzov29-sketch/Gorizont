from django.urls import path

from . import views

app_name = "reader"
urlpatterns = [
    path("<str:kind>/<int:pk>/", views.read, name="read"),
    path("<str:kind>/<int:pk>/file/", views.pdf_file, name="file"),
    path("<str:kind>/<int:pk>/state/", views.state, name="state"),
    path("<str:kind>/<int:pk>/<str:what>/", views.action, name="action"),
]
