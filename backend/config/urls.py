import hmac
import os
import re

from accounts.management_api import accounts
from accounts.operations import health
from accounts.profile import capabilities, profile
from accounts.restricted_admin import site
from collection import s08_management_catalog, s08_schedule
from collection import views as collection_views
from django.conf import settings
from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.urls import include, path
from django.views.decorators.http import require_GET
from observations import views as observation_views
from observations.detail import read_detail
from observations.national_places import RELIEF_ROUTE, national_map_relief
from observations.s04_http import read_view
from samples import views as sample_views


@require_GET
def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return JsonResponse({"web": "ok", "pg": "unavailable"}, status=503)
    response = JsonResponse({"web": "ok", "pg": "ok"})
    nonce = request.headers.get("X-AQ-Probe", "")
    if (proof := os.environ.get("AQ_WEB_PROOF")) and re.fullmatch(r"[a-f0-9]{32}", nonce):
        response["X-AQ-Ready"] = hmac.digest(proof.encode(), nonce.encode(), "sha256").hex()
    return response


urlpatterns = [
    path("admin/", site.urls),
    path("api/v1/admin/accounts/<int:pk>/actions/", accounts),
    path("health/ready/", ready),
    path("api/v1/admin/operations/health/", health),
    path("api/v1/admin/collection-runs/", collection_views.runs),
    path("api/v1/admin/collection-runs/<uuid:run_id>/", collection_views.recover),
    path("api/v1/admin/collection-jobs/<int:pk>/", collection_views.jobs),
    path("api/v1/admin/collection-windows/<int:pk>/", collection_views.windows),
    path("api/v1/admin/catalog/products/", s08_management_catalog.directory),
    path("api/v1/", include("accounts.s08_object_audit")),
    path("api/v1/", include("accounts.s08_receipts")),
    path("api/v1/admin/collection-jobs/<int:pk>/schedule/", s08_schedule.schedule),
    path("api/v1/admin/history-imports/", observation_views.history_imports),
    path("api/v1/", include("collection.s07_urls")),
    path("api/v1/", include("observations.quality_urls")),
    path("api/v1/", include("observations.discovery")),
    path("api/v1/", include("observations.s04_national")),
    path(
        "api/v1/national/map-assets/ne-relief-2.0.0-v1.webp", national_map_relief, name=RELIEF_ROUTE
    ),
    path("api/v1/", include("observations.s04_city")),
    path("api/v1/", include("observations.s04_station")),
    path("api/v1/", include("observations.research_api")),
    path("api/v1/", include("observations.s08_series")),
    path("api/v1/observations/query/", read_view(read_detail, session_bound=True)),
    path("api/v1/observations/current/", observation_views.observations),
    path("api/v1/admin/observation-evidence/", observation_views.evidence),
    path("api/v1/me/", profile),
    path("api/v1/me/capabilities/", capabilities),
    path("api/v1/", include("accounts.s04_favorite_urls")),
    path("api/v1/", include("accounts.research_urls")),
    path("api/v1/auth/", include("accounts.urls")),
    path("api/v1/admin/fixture-runs/", sample_views.fixture_runs),
    path("api/v1/fixtures/observations/", sample_views.observations),
]

if settings.SPA_DIST:
    from .spa import spa_patterns

    urlpatterns += spa_patterns(settings.SPA_DIST)
