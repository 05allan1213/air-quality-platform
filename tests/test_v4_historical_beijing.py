"""Authored rows reproduce the old batch's relationships, never its seven real values."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from collection.models import Job, Run, RunItem, WorkWindow
from django.test import Client
from legacy_receipts import grant_count
from observations.models import (
    Batch,
    CityObservation,
    CityRevision,
    Product,
    Receipt,
    Source,
)
from observations.queries import read_current
from s05_support import city
from test_s05_selection import parent, post, session

pytestmark = pytest.mark.django_db

HOUR = datetime(2026, 11, 22, 9, tzinfo=UTC)
FETCHED = datetime(2026, 11, 22, 9, 30, 19, 647191, UTC)
ORIGIN = UUID("4592102d-dcf2-4fe0-b8a6-1399c154c2d9")
WINDOW = "hourly_label_unspecified"
EXACT = "/api/v1/observations/current/"


def project_sample(actor):
    source = Source.objects.create(namespace="cnemc", publisher="F boundary rehearsal")
    product = Product.objects.create(
        source=source,
        family="C",
        shape="C",
        level="city",
        code="city-live-hour",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
        attribution="F rehearsal",
    )
    place = city(product, "110000", start=HOUR, end=None)
    job = Job.objects.create(product=product, city=place, executor=actor, profile="cnemc-hour-v1")
    window = WorkWindow.objects.create(
        product=product,
        scope_key=f"city:{place.pk}",
        target_start=HOUR,
        target_end=HOUR + timedelta(hours=1),
        profile=job.profile,
    )
    key = CityObservation.objects.create(
        product=product,
        city=place,
        indicator="CO",
        object_code="110000",
        report_kind="hourly",
        window_definition=WINDOW,
        standard_series="not_applicable",
        observed_at_utc=HOUR,
        source_local_date=HOUR.date(),
    )
    revision = CityRevision.objects.create(
        key=key,
        revision_no=1,
        is_current=True,
        value="0.125",
        unit="mg/m³",
        quality="valid",
        kind="initial",
        actor=actor,
        source_description="fixture private field",
    )
    selector = dict(
        product=str(product.pk),
        city=str(place.pk),
        indicator="CO",
        report_kind="hourly",
        window_definition=WINDOW,
        standard_series="not_applicable",
        observed_at=HOUR.isoformat(),
    )

    def contribution(run_id, *, outcome="first", fetched=FETCHED, accepted=True):
        batch = Batch.objects.create(product=product, profile=job.profile, fetched_at=fetched)
        run = Run.objects.create(
            pk=run_id,
            job=job,
            window=window,
            actor=actor,
            executor=actor,
            endpoint="A03",
            batch=batch,
            status="finished",
            request_state="responded",
            reason="manual",
            reserved_at=FETCHED - timedelta(seconds=1),
            fetched_at=FETCHED,
        )
        item = RunItem.objects.create(
            run=run,
            window=window,
            item_key="110000:CO",
            object_code="110000",
            indicator="CO",
            observed_at=HOUR,
            owner=uuid4(),
            generation=1,
            accepted=accepted,
            status="accepted" if accepted else "reread",
        )
        return Receipt.objects.create(
            batch=batch,
            collection_item=item,
            ordinal=1,
            rule_version=1,
            city_revision=revision,
            outcome=outcome,
            collection_metadata={"source_description": "fixture private field"},
        )

    return product, place, revision, selector, contribution


def test_original_batch_is_only_readable_by_named_exact_projection(django_user_model):
    actor = django_user_model.objects.create_superuser("historical-boundary-operator")
    reader = django_user_model.objects.create_user("historical-boundary-reader")
    product, place, revision, selector, contribution = project_sample(actor)
    contribution(ORIGIN)
    contribution(uuid4(), outcome="reread", accepted=False)
    web = session(reader)
    assert Client().get(EXACT, selector).status_code == 403
    result = web.get(EXACT, selector).json()
    assert result["count"] == 1
    row = result["results"][0]
    assert row["revision_id"] == revision.pk and row["value"] == "0.125000"
    assert row["source_description"] == "" and not row.get("source_time")
    assert "fixture private field" not in str(row)
    assert read_current(actor.pk, selector, purpose="analyze")["results"] == []
    assert web.get("/api/v1/catalog/objects/", {"product": product.pk}).json()["results"] == []
    times = {"start": HOUR.isoformat(), "end": (HOUR + timedelta(hours=1)).isoformat()}
    series = web.get(
        "/api/v1/catalog/series/",
        times | dict(product=product.pk, purpose="analysis", method="statistics"),
    )
    assert series.status_code == 200 and not series.json()["results"]
    body = parent(product, [place], method="statistics", hours=1)
    body["selection"].update(times, scope="formal")
    analysis = post(web, "/api/v1/analysis/statistics/", body)
    assert analysis.status_code == 403 and analysis.json()["code"] == "use_denied"
    body["input_version"] = row["input_version"]
    export = post(web, "/api/v1/me/exports/", {"kind": "aggregate", "groups": [body], "fields": []})
    assert export.status_code == 403 and export.json()["code"] == "use_denied"
    assert grant_count() == 0


@pytest.mark.parametrize("case", ["different-run", "different-fetch", "ambiguous", "missing"])
def test_same_city_and_hour_are_not_evidence_of_the_historical_batch(django_user_model, case):
    actor = django_user_model.objects.create_user("historical-lookalike")
    _, _, _, selector, contribution = project_sample(actor)
    if case == "different-run":
        contribution(uuid4())
    elif case == "different-fetch":
        contribution(ORIGIN, fetched=FETCHED + timedelta(seconds=1))
    elif case == "ambiguous":
        contribution(ORIGIN)
        contribution(uuid4(), outcome="content_changed", accepted=False)
    result = read_current(actor.pk, selector)
    assert result["count"] == 0 and result["results"] == []
