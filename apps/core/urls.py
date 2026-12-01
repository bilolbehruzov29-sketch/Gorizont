from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("hub/", views.hub, name="hub"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("manage/broadcast/", views.admin_broadcast, name="admin_broadcast"),
    path("search/", views.search, name="search"),
    path("history/", views.learning_history, name="history"),
    path("manage/users/", views.admin_users, name="admin_users"),
    path("manage/users/new/", views.admin_user_form, name="admin_user_create"),
    path("manage/users/<int:pk>/", views.admin_user_form, name="admin_user_edit"),
    path("manage/users/<int:pk>/block/", views.admin_user_toggle_block, name="admin_user_block"),
    path("manage/users/<int:pk>/delete/", views.admin_user_delete, name="admin_user_delete"),
    path("manage/courses/", views.admin_courses, name="admin_courses"),
    path("manage/enrollments/", views.admin_enrollments, name="admin_enrollments"),
    path("manage/categories/", views.admin_categories, name="admin_categories"),
    path("manage/categories/<int:pk>/", views.admin_categories, name="admin_category_edit"),
    path("manage/audit/", views.admin_audit, name="admin_audit"),
    path("manage/settings/", views.admin_settings, name="admin_settings"),
]
