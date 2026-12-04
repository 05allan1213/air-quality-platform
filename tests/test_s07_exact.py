"""C02: the exact-read version is scoped to the requesting session and contributing batch."""

import re

import pytest
from observations.models import Receipt, StationObservation
from observations.policy import Denied
from observations.queries import read_current
from s02_support import (
    START,
    candidate,
    create_product,
    create_site,
    ingest_fixture,
    selector,
)
from s05_http import loopback
from s05_support import HOUR
from s05_support import candidate as local_candidate
from v4_collection_f import collect, collection_product, collection_window

pytestmark = pytest.mark.django_db(transaction=True)


def test_exact_read_requires_source_of_the_reporting_site_and_code(django_user_model):
    reader = django_user_model.objects.create_user("r08-exact-station-reader")
    product = collection_product(connector=True)
    original = product.source_reference
    # The unversioned directory cannot establish a collection site's source, even
    # when the observation itself has a valid Run, Batch and contribution.
    product.source_reference = None
    site = create_site(product)
    product.source_reference = original
    job, window = collection_window(reader, product, site.city, START)
    collect(job, window, [(site, local_candidate(product, at=START))], START + HOUR)
    params = selector(product, site)
    with pytest.raises(Denied):
        read_current(reader.pk, params)
    site.source_reference = original
    site.save(update_fields=["source_reference"])
    with pytest.raises(Denied):
        read_current(reader.pk, params)
    site.station.stationidentifier_set.update(source_reference=original)
    [row] = read_current(reader.pk, params)["results"]
    assert row["attribution"] == original.credit


def test_exact_version_tracks_only_visible_changes(django_user_model):
    operator = django_user_model.objects.create_user(
        "s07-exact-operator", is_superuser=True, is_staff=True
    )
    reader = django_user_model.objects.create_user("s07-exact", password="s05-test-only")
    other = django_user_model.objects.create_user("s07-exact-other", password="s05-test-only")
    product = create_product()
    site = create_site(product)
    batch, _ = ingest_fixture(operator.pk, product.pk, "exact-1", "F", [candidate(product, 1)])
    query = selector(product, site)
    with loopback(reader) as (web, _):

        def get():
            return web.get("/api/v1/observations/current/", params=query)

        def version():
            response = get()
            assert response.status_code == 200
            body = response.json()
            assert body["count"] == 1
            row = body["results"][0]
            assert set(row).isdisjoint({"rights", "rights_version", "grants"})
            assert set(body).isdisjoint({"rights", "rights_version", "grants"})
            mark = row["input_version"]
            assert isinstance(mark, str) and re.fullmatch(r"[0-9a-f]{64}", mark)
            return mark, row["revision_id"]

        first, original = version()
        with loopback(other) as (peer, _):
            response = peer.get("/api/v1/observations/current/", params=query)
            assert response.status_code == 200
            [row] = response.json()["results"]
            assert row["revision_id"] == original and row["input_version"] != first
        product.attribution = "S07 mutable product attribution is not batch evidence"
        product.save(update_fields=["attribution"])
        assert version() == (first, original)
        hidden, _ = ingest_fixture(
            operator.pk, product.pk, "exact-other-hour", "F", [candidate(product, at=START + HOUR)]
        )
        hidden.redacted = True
        hidden.save(update_fields=["redacted"])
        assert version() == (first, original)
        second_batch, _ = ingest_fixture(
            operator.pk, product.pk, "exact-2", "F", [candidate(product, 2, value="12")]
        )
        second, changed = version()
        key = StationObservation.objects.get(product=product, observed_at_utc=START)
        assert changed == key.revisions.get(is_current=True).pk != original
        assert second != first
        receipt = second_batch.receipts.get()
        duplicate = Receipt.objects.create(
            batch=second_batch,
            station_revision_id=changed,
            outcome=receipt.outcome,
            ordinal=receipt.ordinal + 1,
            rule_version=receipt.rule_version,
        )
        obscured = get()
        assert obscured.status_code == 200 and obscured.json()["results"] == []
        duplicate.delete()
        assert version() == (second, changed)
        second_batch.redacted = True
        second_batch.save(update_fields=["redacted"])
        response = get()
        assert response.status_code == 200 and response.json()["results"] == []
        assert response.json()["reason"] == "no_observation_at_time"
        assert batch.receipts.filter(station_revision_id=original).exists()


def test_exact_series_and_local_report_date(django_user_model):
    from s05_support import city, product

    user = django_user_model.objects.create_user("exact-day-reader", password="s05-test-only")
    with loopback(user) as (web, _):
        for shape in ("C", "D"):
            p = product("exact-" + shape, shape, timezone="Asia/Shanghai")
            entity = city(p)
            conditions = selector(p, entity)
            if shape == "D":
                del conditions["observed_at"]
                conditions.update(
                    local_report_date="2024-01-02",
                    report_kind="daily",
                    window_definition="local_daily",
                )
            reply = web.get("/api/v1/observations/current/", params=conditions)
            assert reply.status_code == 200 and reply.json()["reason"] == "no_observation_at_time"
            for invalid in (
                {"standard_series": "unknown"},
                {"window_definition": "rolling_8h_right_label", "report_kind": "rolling_8h"},
            ):
                response = web.get("/api/v1/observations/current/", params=conditions | invalid)
                assert (response.status_code, response.json()) == (400, {"code": "invalid_request"})
