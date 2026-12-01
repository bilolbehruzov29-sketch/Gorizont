from django.urls import path

from . import views

app_name = "library"
urlpatterns = [
    path("", views.books, name="books"),
    path("books/<int:pk>/", views.book_detail, name="book"),
    path("books/manage/", views.manage_books, name="manage_books"),
    path("books/manage/new/", views.book_form, name="book_create"),
    path("books/manage/<int:pk>/", views.book_form, name="book_edit"),
    path("books/manage/<int:pk>/delete/", views.book_delete, name="book_delete"),
    # course/teacher materials (documents), kept separate from books
    path("materials/", views.item_list, name="list"),
    path("materials/upload/", views.item_upload, name="upload"),
    path("materials/<int:pk>/download/", views.item_download, name="download"),
    path("materials/<int:pk>/delete/", views.item_delete, name="delete"),
]
