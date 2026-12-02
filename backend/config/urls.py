from django.db import connection
from django.http import FileResponse, JsonResponse
from django.urls import include, path
from django.views.decorators.http import require_safe

from .settings import WEB_DIST


@require_safe
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "database unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


@require_safe
def workspace(request):
    try:
        return FileResponse((WEB_DIST / "index.html").open("rb"), content_type="text/html")
    except FileNotFoundError:
        return JsonResponse({"error": "Build the web workspace before starting the server."}, status=503)


urlpatterns = [
    path("healthz/", health),
    path("api/", include("workspace.urls")),
    path("", workspace),
]
