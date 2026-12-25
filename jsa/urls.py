from pathlib import Path

from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.views.static import serve

from jobs import favorites, views, workspace
from jobs.agent.views import endpoint as agent_endpoint

handler404 = views.missing
urlpatterns = [
    path("agent/", agent_endpoint),
    path("api/v1/agent/tasks", agent_endpoint),
    path("api/v1/agent/tasks/<uuid:handle>", agent_endpoint),
    path(
        "accounts/login/",
        LoginView.as_view(
            template_name="jobs/login.html",
            next_page="/library/",
            extra_context={"library": True},
        ),
    ),
    path("accounts/logout/", LogoutView.as_view(next_page="/")),
    path("library/", workspace.library),
    path("library/favorites/", favorites.favorites),
    *[
        path("api/v1/" + name + suffix, workspace.endpoint, {"resource": name})
        for name in ("saved-searches", "favorites", "feedback")
        for suffix in ("", "/<uuid:pk>")
    ],
    path("admin/", admin.site.urls),
    path(
        "static/admin/<path:path>",
        serve,
        {"document_root": Path(str(admin.__file__)).parent / "static" / "admin"},
    ),
    path("mainland/", views.mainland),
    path("", views.home),
    path("china/", views.home),
    path("live/", views.home),
    path("s/<uuid:handle>/", views.home),
    path("s/<uuid:handle>/manage/", views.manage_session),
    path("s/<uuid:handle>/<uuid:job_id>/", views.home),
    path("open/<uuid:handle>/<uuid:job_id>/", views.entry),
    path("api/v1/intents", views.intent),
    path("api/v1/searches", views.start),
    path("api/v1/searches/<uuid:handle>", views.search_api),
    path("api/v1/jobs/<uuid:job_id>", views.detail),
]
