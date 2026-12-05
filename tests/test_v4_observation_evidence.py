"""Authored PG inputs exercise the review endpoint; no source download or copied values."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.test import Client
from legacy_receipts import grant_count
from observations import queries, shenzhen_daily
from observations.models import Batch, QualityIssue, Receipt
from observations.policy import Denied
from s02_support import create_product
from test_v4_historical_beijing import ORIGIN, project_sample

pytestmark = pytest.mark.django_db
URL = "/api/v1/admin/observation-evidence/"


@pytest.fixture
def sample(django_user_model):
    operator = django_user_model.objects.create_superuser("r08-evidence-writer")
    reader = django_user_model.objects.create_user("r08-evidence-viewer")
    reader.user_permissions.add(Permission.objects.get(codename="review_observation"))
    captured = datetime(2026, 8, 1, tzinfo=UTC)
    rows = {
        date(2026, 1, 1) + timedelta(days=i): {"aqi": i, "source_quality_text": "F status"}
        for i in range(102)
    }
    batch, created = shenzhen_daily.import_rows(operator.pk, captured, rows, reason="F-test")
    assert created and grant_count() == 0
    web = Client()
    web.force_login(reader)
    return batch, web, reader


def test_source_evidence_paginates_only_unique_contributions(sample, django_user_model):
    batch, web, reader = sample
    rows = list(batch.receipts.select_related("city_revision").order_by("pk"))
    other_batch = Batch.objects.create(product=create_product("foreign-batch"), profile="other")
    Receipt.objects.create(
        batch=other_batch,
        ordinal=1,
        rule_version=1,
        city_revision=rows[0].city_revision,
        outcome="first",
        locator="private",
    )
    # A repeated non-contributing delivery does not grant evidence access to the other batch.
    Receipt.objects.create(
        batch=other_batch,
        ordinal=2,
        rule_version=1,
        city_revision=rows[1].city_revision,
        outcome="reread",
        locator="private",
    )
    for code, issue_batch in (("late", batch), ("wrong-batch", other_batch)):
        QualityIssue.objects.create(
            product=batch.product, batch=issue_batch, receipt=rows[1], code=code
        )
    selector = {"product": batch.product_id, "batch": batch.pk}
    response = web.get(URL, selector)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    first = response.json()
    assert [r["receipt_id"] for r in first["receipts"]] == [r.pk for r in rows[1:101]]
    assert first["issues"] == ["late"] and first["next_after"] == rows[100].pk
    assert first["attribution"] == batch.source_reference.credit
    assert not {"locator", "raw_value", "raw_unit", "source_token"} & first["receipts"][0].keys()
    assert not {"raw_value", "raw_unit", "source_token"} & first["receipts"][0]["revision"].keys()
    tail = web.get(URL, selector | {"after": first["next_after"]}).json()
    assert [r["receipt_id"] for r in tail["receipts"]] == [rows[101].pk] and tail[
        "next_after"
    ] is None
    key = {"product": batch.product_id, "city_key": rows[1].city_revision.key_id}
    detail = web.get(URL, key).json()
    assert [rev["revision_id"] for rev in detail["revisions"]] == [rows[1].city_revision_id]
    assert len(detail["receipts"]) == 1 and detail["issues"] == ["late"]
    assert "private" not in str(detail) and detail["receipts"][0]["batch_id"] == batch.pk
    assert web.get(URL, selector | {"batch": other_batch.pk}).status_code == 403
    assert web.get(URL, key | {"city_key": rows[0].city_revision.key_id}).status_code == 403
    assert Client().get(URL, key).status_code == 403
    reader.user_permissions.clear()
    assert web.get(URL, selector).status_code == 403
    assert grant_count() == 0


def test_old_beijing_exact_exception_never_includes_review(django_user_model):
    admin = django_user_model.objects.create_superuser("r08-beijing-reviewer")
    product, _, revision, _, contribute = project_sample(admin)
    first = contribute(ORIGIN)
    contribute(uuid4(), outcome="reread", accepted=False)
    for params in ({"batch": first.batch_id}, {"city_key": revision.key_id}):
        with pytest.raises(Denied):
            queries.read_evidence(
                admin.pk, {k: str(v) for k, v in (params | {"product": product.pk}).items()}
            )


def test_recheck_source_after_projecting_page(sample, monkeypatch):
    batch, _, reader = sample
    original = queries.metadata

    def lose_lineage(product, revision, receipt):
        Batch.objects.filter(pk=batch.pk).update(redacted=True)
        return original(product, revision, receipt)

    monkeypatch.setattr(queries, "metadata", lose_lineage)
    with pytest.raises(Denied):
        queries.read_evidence(reader.pk, {"batch": str(batch.pk), "product": str(batch.product_id)})
