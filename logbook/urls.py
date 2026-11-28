from django.contrib.auth import views as auth_views
from django.urls import path

from . import pwa, views

urlpatterns = [
    path("", views.session_list, name="session_list"),
    path("manifest.webmanifest", pwa.manifest, name="manifest"),
    path("sessions/new/", views.session_create, name="session_create"),
    path("sessions/<int:pk>/", views.session_detail, name="session_detail"),
    path("sessions/<int:pk>/ascents/new/", views.ascent_create, name="ascent_create"),
    path("sessions/<int:pk>/ascents/form/", views.ascent_form, name="ascent_form"),
    path("sessions/<int:pk>/routes/search/", views.route_search, name="route_search"),
    path("ascents/<int:pk>/edit/", views.ascent_edit, name="ascent_edit"),
    path("ascents/<int:pk>/delete/", views.ascent_delete, name="ascent_delete"),
    path(
        "outdoor-ascents/<int:pk>/edit/",
        views.outdoor_ascent_edit,
        name="outdoor_ascent_edit",
    ),
    path(
        "outdoor-ascents/<int:pk>/delete/",
        views.outdoor_ascent_delete,
        name="outdoor_ascent_delete",
    ),
    path("sessions/<int:pk>/edit/", views.session_edit, name="session_edit"),
    path("sessions/<int:pk>/delete/", views.session_delete, name="session_delete"),
    path("routes/<int:pk>/edit/", views.route_edit, name="route_edit"),
    path(
        "outdoor-routes/<int:pk>/edit/",
        views.outdoor_route_edit,
        name="outdoor_route_edit",
    ),
    path("gyms/", views.gym_list, name="gym_list"),
    path("gyms/new/", views.gym_create, name="gym_create"),
    path("gyms/<int:pk>/edit/", views.gym_edit, name="gym_edit"),
    path("gyms/<int:pk>/delete/", views.gym_delete, name="gym_delete"),
    path("crags/", views.crag_list, name="crag_list"),
    path("crags/new/", views.crag_create, name="crag_create"),
    path("crags/<int:pk>/edit/", views.crag_edit, name="crag_edit"),
    path("crags/<int:pk>/delete/", views.crag_delete, name="crag_delete"),
    path("grades/options/", views.grade_options, name="grade_options"),
    path("results/options/", views.result_options, name="result_options"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]
