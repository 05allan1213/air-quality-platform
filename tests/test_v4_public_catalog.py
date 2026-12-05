import io
from datetime import UTC, date, datetime

import pytest
from collection.models import Job, Run
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from legacy_receipts import grant_count
from observations.models import Batch, CityObservation, Product, SourceReference
from observations.normalization import STANDARD_2026
from observations.shenzhen_daily import import_rows
from test_s04_national import formal_product
from test_v4_historical_beijing import ORIGIN, project_sample

pytestmark = pytest.mark.django_db(transaction=True)
NATIONAL = "/api/v1/overview/national/"


def test_empty_catalog_boots_no_data_without_jobs_or_approvals(django_user_model):
    reader = django_user_model.objects.create_user("cold-national-reader")
    web = Client()
    web.force_login(reader)
    out = io.StringIO()
    for _ in range(2):
        call_command("init_public_catalog", stdout=out)
    product = Product.objects.get(source__namespace="cnemc", code="city-list-hour")
    assert out.getvalue().splitlines() == [str(product.pk)] * 2
    assert product.source_reference_id is None and product.source.collection_limits is None
    assert grant_count() == 0
    assert not any(m.objects.exists() for m in (SourceReference, Job, Run, Batch, CityObservation))
    assert Client().get(NATIONAL).status_code == 403
    with CaptureQueriesContext(connection) as captured:
        response = web.get(NATIONAL, {"home": "1", "map_version": "points-v1", "map_limit": "400"})
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        page = response.json()
        assert (page["state"], page["snapshot_at"], page["results"]) == ("no_data", None, [])
        assert page["selection"]["product"] == product.pk
        hours = web.get(
            NATIONAL + "hourly/",
            {
                "start": "2026-12-01T04:00:00Z",
                "end": "2026-12-01T06:00:00Z",
                "standard_series": STANDARD_2026,
            },
        )
        assert hours.status_code == 200
        points = hours.json()["points"]
        assert len(points) == 2 and all(point["state"] == "no_data" for point in points)
        assert all(point["ratio"] is None and point["expected"] is None for point in points)
    assert grant_count() == 0
    assert not any("observations_usegrant" in row["sql"] for row in captured.captured_queries)
    assert not Job.objects.exists()


def test_formal_directory_does_not_consult_historical_grants(django_user_model):
    owner = django_user_model.objects.create_superuser("r08-unverified-catalog")
    product, _, rev, selector, contribute = project_sample(owner)
    contribute(ORIGIN)
    # The alias of a historical product has no recognized publication provenance.
    Product.objects.filter(pk=product.pk).update(code="unverified-hourly")
    web = Client()
    web.force_login(owner)
    with CaptureQueriesContext(connection) as captured:
        catalog = web.get("/api/v1/catalog/objects/", {"product": product.pk})
        assert catalog.status_code == 200 and catalog.json()["results"] == []
        assert web.get("/api/v1/observations/current/", selector).status_code == 403
        evidence = web.get(
            "/api/v1/admin/observation-evidence/", {"product": product.pk, "city_key": rev.key_id}
        )
        assert evidence.status_code == 403
    assert grant_count() == 0
    assert not any("observations_usegrant" in row["sql"] for row in captured.captured_queries)


def test_unavailable_a01_does_not_hide_shenzhen_daily_reports(django_user_model):
    operator = django_user_model.objects.create_superuser("r08-independent-report")
    national = formal_product()
    batch, _ = import_rows(
        operator.pk,
        datetime(2026, 8, 1, tzinfo=UTC),
        {date(2026, 1, 1): {"aqi": 17, "source_quality_text": "F status"}},
        reason="F-test",
    )
    web = Client()
    web.force_login(django_user_model.objects.create_user("r08-independent-reader"))
    response = web.get("/api/v1/catalog/objects/")
    assert response.status_code == 200
    [item] = response.json()["results"]
    assert item["product"] == batch.product_id != national.pk and item["shape"] == "D"
    endpoint = "/api/v1/catalog/objects/"
    product_view = web.get(endpoint, {"view": "query_products"})
    assert product_view.status_code == 200
    assert product_view.json() == {
        "view": "query_products",
        "results": [item],
        "page": {"page_size": 50, "next_cursor": None},
    }
    assert item["link"] == item["history_link"]
    assert item["link"].startswith("/api/v1/observations/current/?")
    exact = web.get(item["link"])
    assert exact.status_code == 200 and exact.json()["count"] == 1
    assert web.get(endpoint, {"observation_city": item["city"]}).json()["results"] == [item]
    assert (
        web.get(endpoint, {"favorite_city": item["city"]}).json()["results"] == []
    )  # D is not a favorite product
    from observations.models import City

    foreign = City.objects.create(source=national.source, name=item["name"], geography="other")
    for identity in (foreign.pk, foreign.pk + 9999):
        scoped = web.get(endpoint, {"observation_city": identity})
        assert scoped.status_code == 200 and scoped.json()["results"] == []
    mixed = web.get(endpoint, {"city": item["city"], "observation_city": item["city"]})
    assert mixed.status_code == 400 and mixed.json() == {"code": "invalid_request"}
    assert (
        item["local_report_date"] == "2026-01-01"
        and item["attribution"] == batch.source_reference.credit
    )
