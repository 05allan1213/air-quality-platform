"""Exact observations respect registered source evidence and the current actor."""

from datetime import timedelta
from decimal import Decimal

import pytest
from observations.models import Batch, StationObservation, StationRevision
from observations.policy import Denied
from observations.queries import read_current, read_evidence
from s02_support import START, candidate, create_product, create_site, selector
from s02_support import ingest_fixture as ingest_batch

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def operator(django_user_model):
    return django_user_model.objects.create_user("s02-operator", is_staff=True, is_superuser=True)


def test_exact_read_respects_synthetic_space_disputes_and_role(operator, django_user_model):
    product = create_product()
    site = create_site(product)
    reader = django_user_model.objects.create_user("s02-reader")
    ingest_batch(operator.pk, product.pk, "origin", "f-test-v1", [candidate(product, 1, "10")])
    query = selector(product, site)
    current = read_current(reader.pk, query)
    assert current["count"] == 1 and current["synthetic"]
    assert Decimal(current["results"][0]["value"]) == 10
    with pytest.raises(Denied, match="use_denied"):
        read_current(reader.pk, {k: v for k, v in query.items() if k != "scope"})
    empty = read_current(reader.pk, selector(product, site, at=START + timedelta(hours=1)))
    assert empty["count"] == 0 and empty["reason"] == "no_observation_at_time"
    ingest_batch(operator.pk, product.pk, "conflict", "f-test-v1", [candidate(product, 1, "20")])
    disputed = read_current(reader.pk, query)
    assert disputed["count"] == 0 and disputed["reason"] == "unresolved_dispute"
    key = StationObservation.objects.get(product=product)
    evidence = {"product": str(product.pk), "scope": "synthetic", "station_key": str(key.pk)}
    with pytest.raises(Denied, match="permission_denied"):
        read_evidence(reader.pk, evidence)
    reviewed = read_evidence(operator.pk, evidence)
    assert reviewed["disputed"]
    assert {(row["candidate"], Decimal(row["value"])) for row in reviewed["revisions"]} == {
        (True, Decimal(20)),
        (False, Decimal(10)),
    }


def test_loss_of_contributing_batch_excludes_exact_read_and_preserves_revision(operator):
    product = create_product()
    site = create_site(product)
    batch, _ = ingest_batch(operator.pk, product.pk, "first", "f-test-v1", [candidate(product, 1)])
    query = selector(product, site)
    before = read_current(operator.pk, query)["results"][0]
    reviewed = read_current(operator.pk, query, "analyze")["results"][0]
    assert before["revision_id"] == reviewed["revision_id"]

    Batch.objects.filter(pk=batch.pk).update(redacted=True)
    for purpose in ("display", "analyze"):
        after = read_current(operator.pk, query, purpose)
        assert after["count"] == 0 and after["reason"] == "no_observation_at_time"
    assert (
        StationRevision.objects.get(key__product=product, is_current=True).pk
        == before["revision_id"]
    )


def test_exact_read_rechecks_active_actor_and_analysis_permission(operator, django_user_model):
    reader = django_user_model.objects.create_user("reader")
    product = create_product()
    site = create_site(product)
    ingest_batch(operator.pk, product.pk, "first", "f-test-v1", [candidate(product, 1)])
    query = selector(product, site)
    assert read_current(reader.pk, query)["count"] == 1
    with pytest.raises(Denied, match="permission_denied"):
        read_current(reader.pk, query, "analyze")
    django_user_model.objects.filter(pk=reader.pk).update(is_active=False)
    with pytest.raises(Denied, match="permission_denied"):
        read_current(reader.pk, query)


@pytest.mark.parametrize(
    "override",
    [
        {"observed_at": "9999-12-31T23:00:00Z"},
        {"observed_at": "0001-01-01T00:00:00Z", "window_definition": "hourly_right_label"},
        {"local_report_date": "9999-12-31"},
        {"local_report_date": "2024-W01-1"},
        {"observed_at": "2024-01-01T00:00:00Z", "window_definition": "local_daily"},
    ],
)
def test_exact_selector_rejects_invalid_anchor_or_unrepresentable_scope(operator, override):
    product = create_product()
    query = selector(product, create_site(product), **override)
    if "local_report_date" in override:
        query.pop("observed_at")
        query.update(report_kind="daily", window_definition="local_daily")
    with pytest.raises(Denied, match="invalid_request"):
        read_current(operator.pk, query)
