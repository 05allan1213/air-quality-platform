"""A daily source sample is not a manually executable A01 collection job."""

from datetime import timedelta
from uuid import uuid4

import pytest
from collection import services
from collection.models import Job, Run, WorkWindow
from collection.registration import install
from django.contrib.auth.models import Permission
from legacy_receipts import grant_count
from observations import national_source
from observations.policy import clock
from s05_http import loopback

from tests.collection.test_v4_national_source import LIMITS


@pytest.mark.django_db(transaction=True)
def test_source_sample_is_scheduled_only_before_ledger_entry(
    settings, django_user_model, monkeypatch
):
    settings.CNEMC_FIXTURE_HTTP = True
    operator = django_user_model.objects.create_user(
        "a01-sample-operator", password="s05-test-only"
    )
    operator.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="observations",
            codename__in=("manage_collection", "run_collection", "review_observation"),
        )
    )
    code = "city-list-hour"
    material = national_source.publication_material()["cnemc.fixture"][0]
    ids = install(
        operator.pk,
        dict(
            namespace="cnemc.fixture",
            collection_limits=LIMITS,
            products=[
                dict(
                    code=code,
                    evidence="Authored F material",
                    attribution=material["credit"],
                    source_reference={k: material[k] for k in ("dataset", "version")},
                )
            ],
            jobs=[dict(product=code, executor=operator.pk, selection={"mode": "all"})],
        ),
    )
    job = Job.objects.get(pk=ids["jobs"][0])
    target = clock().replace(minute=0, second=0, microsecond=0)
    due = clock()
    Job.objects.filter(pk=job.pk).update(enabled=True, next_due_at=due)
    published = []
    monkeypatch.setattr(services, "publish", published.append)
    selector = {
        "product": job.product_id,
        "scope": "synthetic",
        "purpose": "execute",
        "target": target.isoformat(),
    }
    catalogue = "/api/v1/admin/catalog/products/"
    registration = "/api/v1/admin/collection-runs/"
    with loopback(operator) as (web, _):
        candidate = web.get(catalogue, params=selector | {"reason": "manual"})
        assert candidate.status_code == 200 and candidate.json()["results"][0]["job"] == job.pk
        # Exercise the actual reason, time and registration gates on the loopback dataset only.
        reference_id = job.product.source_reference_id
        monkeypatch.setattr(national_source, "SAMPLE_TIMES", (target,))
        monkeypatch.setattr(national_source, "SAMPLE_DEADLINE", target + timedelta(hours=2))
        monkeypatch.setattr(
            national_source,
            "local_sample",
            lambda reference: reference and reference.pk == reference_id,
        )
        for reason in ("manual", "review", "backfill"):
            options = web.get(catalogue, params=selector | {"reason": reason})
            assert options.status_code == 200 and options.json()["results"] == []
            response = web.post(
                registration,
                json=dict(
                    job=job.pk, reason=reason, target=selector["target"], request_id=str(uuid4())
                ),
            )
            assert response.status_code == 403 and response.json() == {
                "code": "outside_source_sample"
            }
    assert not Run.objects.exists() and not WorkWindow.objects.exists() and published == []

    services.scheduled(job.pk)
    scheduled = Run.objects.get()
    assert scheduled.reason == "scheduled" and scheduled.scheduled_for == due
    assert scheduled.source_reference_id == reference_id and published == [scheduled.pk]
    token = services.claim(scheduled.pk)
    assert services.reserve(scheduled.pk, token)[0] == "A01"
    services.record_failure(
        scheduled.pk, token, "upstream_transient", action="retry", responded=True
    )
    # Retry timer from an earlier deployment must not create another acquisition attempt.
    Run.objects.filter(pk=scheduled.pk).update(next_retry_at=clock() - timedelta(seconds=1))
    services.retry_due(scheduled.pk)
    scheduled.refresh_from_db()
    assert scheduled.reserved_at is not None and scheduled.next_retry_at is None
    assert Run.objects.count() == WorkWindow.objects.count() == 1 and published == [scheduled.pk]
    assert grant_count() == 0
