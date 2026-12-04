"""Quality entrypoints on real PG with authored, source-pinned ledger rows."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from accounts.models import GovernanceAction
from collection.admission import data_scope
from collection.cnemc_jobs import PROFILE
from collection.models import Job, Run, RunItem, WorkWindow
from legacy_receipts import grant_count
from observations.models import (
    Batch,
    City,
    CityObservation,
    CityRevision,
    Product,
    QualityIssue,
    Receipt,
    Source,
    SourceReference,
)
from observations.national_source import SAMPLE_TIMES, publication_material
from observations.policy import clock
from observations.quality_events import record_run_issue
from test_s06_accounts import permission, sign_in
from test_s06_accounts import sql_hook as sql_hook
from test_s06_accounts import web_clients as web_clients
from test_s06_quality import QUALITY, action, ask, check
from test_s08_object_audit import audit
from test_v4_historical_beijing import ORIGIN, project_sample

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "quality-lineage dedicated verification"
LOOKUP = "/api/v1/admin/command-receipts/lookup/"


@pytest.fixture
def users(django_user_model, web_clients):
    def create(role, *perms):
        principal = django_user_model.objects.create_user(role, password=PASSWORD)
        principal.user_permissions.add(*(permission(name) for name in perms))
        return principal, sign_in(web_clients(), principal, PASSWORD)

    review = "observations.review_observation"
    adjudicate = "accounts.adjudicate_quality"
    return (
        create("operator", review, adjudicate),
        create("peer", review, adjudicate),
        create("reviewer", review),
        create("ordinary"),
    )


def input_run(actor, *, namespace="cnemc.fixture"):
    source = Source.objects.create(namespace=namespace)
    ref = SourceReference.objects.create(source=source, **publication_material()[namespace][0])
    synthetic = namespace == "cnemc.fixture"
    product = Product.objects.create(
        source=source,
        source_reference=ref,
        code="city-list-hour",
        family="F" if synthetic else "L",
        shape="L",
        level="city",
        synthetic=synthetic,
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    job = Job.objects.create(product=product, profile=PROFILE, executor=actor)
    at = SAMPLE_TIMES[0]
    window = WorkWindow.objects.create(
        product=product,
        scope_key="national",
        target_start=at,
        target_end=at + timedelta(hours=1),
        profile=PROFILE,
    )
    batch = Batch.objects.create(product=product, profile=PROFILE, source_reference=ref)
    run = Run.objects.create(
        job=job,
        window=window,
        executor=actor,
        actor=actor,
        endpoint="A01",
        source_reference=ref,
        request_state="responded",
        reserved_at=at,
        batch=batch,
        status="finished",
        reason="scheduled",
        scheduled_for=at,
    )
    return product, run


def issue_for_run(product, run):
    scope = data_scope(run.job, run.window.target_start, run.window.target_end)
    return record_run_issue(run, "structure_drift", scope, batch=run.batch, rule=1)


def list_events(web, product):
    return web.get(
        QUALITY,
        params={"product": product.pk, "scope": "synthetic" if product.synthetic else "formal"},
    )


def lookup(web, event, data):
    return web.post(LOOKUP, json={"family": "quality", "target": event.pk, "command": data})


def command(preview, verb):
    (available,) = [row for row in preview["allowed_actions"] if row["action"] == verb]
    (reason,) = available["reason_codes"]
    return dict(
        action=verb,
        reason_code=reason,
        request_id=str(uuid4()),
        expected_version=preview["event_version"],
        evidence_ref=None,
    )


def test_zero_grants_roles_action_audit_and_owned_receipt(users):
    (actor, web), (_, peer), (_, reviewer), (_, ordinary) = users
    product, run = input_run(actor)
    event = issue_for_run(product, run)
    assert event and grant_count() == 0
    assert check(list_events(ordinary, product), 403) == {"code": "permission_denied"}
    assert check(ordinary.get(f"{QUALITY}{event.pk}/"), 403) == {"code": "permission_denied"}
    assert [row["id"] for row in check(list_events(reviewer, product), 200)["results"]] == [
        event.pk
    ]
    assert ask(reviewer, event)["allowed_actions"] == []
    preview = ask(web, event)
    assert {row["action"] for row in preview["allowed_actions"]} == {"claim", "hold", "close"}
    data = command(preview, "claim")
    assert action(reviewer, event, data, 403) == {"code": "permission_denied"}
    applied = action(web, event, data)
    assert action(web, event, data)["action_id"] == applied["action_id"]
    assert check(lookup(web, event, data), 200)["action"] == "claim"
    assert check(lookup(peer, event, data), 404) == {"code": "not_found"}
    assert [
        row["action"] for row in check(audit(reviewer, "quality_issue", event.pk), 200)["results"]
    ] == ["claim"]
    assert action(peer, event, command(preview, "close"), 409) == {"code": "precondition_conflict"}
    assert GovernanceAction.objects.count() == 1 and grant_count() == 0


def test_source_event_rejects_mismatched_target_and_sample_outside_instance(users):
    (actor, web), *_ = users
    synthetic, run = input_run(actor)
    sample, sample_run = input_run(actor, namespace="cnemc")
    assert issue_for_run(sample, sample_run) is None
    for product, origin, batch in (
        (sample, sample_run, sample_run.batch),
        (synthetic, run, sample_run.batch),
    ):
        scope = data_scope(origin.job, origin.window.target_start, origin.window.target_end)
        event = QualityIssue.objects.create(
            product=product,
            run=origin,
            batch=batch,
            code="invalid_structure",
            scope=scope.serialize(),
        )
        assert check(list_events(web, product), 200)["results"] == []
        assert check(web.get(f"{QUALITY}{event.pk}/"), 404) == {"code": "not_found"}
        assert check(audit(web, "quality_issue", event.pk), 403) == {"code": "use_denied"}


def test_historical_beijing_exact_batch_does_not_enter_quality_governance(users):
    (actor, web), *_ = users
    product, _, revision, _, contribution = project_sample(actor)
    evidence = contribution(ORIGIN)
    event = QualityIssue.objects.create(
        product=product,
        city_key=revision.key,
        code="unordered_conflict",
        batch=evidence.batch,
        receipt=evidence,
    )
    assert check(list_events(web, product), 200)["results"] == []
    assert check(web.get(f"{QUALITY}{event.pk}/"), 404) == {"code": "not_found"}
    assert not GovernanceAction.objects.exists() and grant_count() == 0


def test_unique_key_contribution_does_not_ignore_another_product_contender(users):
    (actor, web), *_ = users
    product, run = input_run(actor)
    at = run.window.target_start
    city = City.objects.create(source=product.source, name="Authored city")
    key = CityObservation.objects.create(
        product=product,
        city=city,
        indicator="AQI",
        object_code="990001",
        report_kind="hourly",
        window_definition="hourly_label_unspecified",
        standard_series="unknown",
        observed_at_utc=at,
        source_local_date=at.date(),
    )
    revision = CityRevision.objects.create(
        key=key,
        revision_no=1,
        is_current=True,
        value=10,
        unit="1",
        quality="valid",
        actor=actor,
        kind="initial",
    )
    item = RunItem.objects.create(
        run=run,
        window=run.window,
        item_key="authored",
        object_code=key.object_code,
        indicator=key.indicator,
        observed_at=at,
        owner=uuid4(),
        generation=1,
        accepted=True,
        status="accepted",
    )
    evidence = Receipt.objects.create(
        batch=run.batch,
        city_revision=revision,
        collection_item=item,
        ordinal=1,
        rule_version=1,
        outcome="first",
    )
    event = QualityIssue.objects.create(
        product=product,
        city_key=key,
        batch=run.batch,
        receipt=evidence,
        run=run,
        run_item=item,
        code="late",
    )
    preview = ask(web, event)
    assert preview["current_revision"] == revision.pk and preview["evidence"] == {}
    replay = command(preview, "claim")
    action(web, event, replay)

    other, _ = input_run(actor, namespace="cnemc")
    opaque = Batch.objects.create(product=other, profile="other")
    Receipt.objects.create(
        batch=opaque, city_revision=revision, ordinal=1, rule_version=1, outcome="first"
    )
    assert check(web.get(f"{QUALITY}{event.pk}/"), 404) == {"code": "not_found"}
    assert check(list_events(web, product), 200)["results"] == []
    assert check(lookup(web, event, replay), 404) == {"code": "not_found"}
    assert check(audit(web, "quality_issue", event.pk), 403) == {"code": "use_denied"}


def test_competing_claims_share_one_version(users):
    (actor, web), (peer, other), *_ = users
    product, run = input_run(actor)
    event = issue_for_run(product, run)
    start = Barrier(2)

    def claim(client):
        data = command(ask(client, event), "claim")
        start.wait(timeout=6)
        response = client.post(f"{QUALITY}{event.pk}/actions/", json=data)
        return response.status_code, data

    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(claim, client) for client in (web, other)]
        results = [call.result(timeout=12) for call in calls]
    assert sorted(status for status, _ in results) == [200, 409]
    event.refresh_from_db()
    winner = results[0][0] == 200
    assert (event.handler_id, event.event_version) == (actor.pk if winner else peer.pk, 1)
    assert (
        GovernanceAction.objects.filter(created_at__lte=clock(), target=str(event.pk)).count() == 1
    )
    assert grant_count() == 0
