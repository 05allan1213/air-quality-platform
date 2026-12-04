"""S08 operational health enhancement and first-valid-write proof."""

import json
from datetime import datetime, timedelta

import pytest
from accounts.research_session import SessionCheck
from collection import adapters, services, writer
from collection.models import Run
from django.contrib.auth.models import Permission
from observations.models import (
    CityObservation,
    CityRevision,
    QualityIssue,
    Receipt,
    Source,
)
from observations.policy import clock
from s02_support import BOUNDARY
from s05_http import loopback
from test_s07_operations import account, seed_windows, success

from tests.collection.test_collection_postgres import (
    LIMITS,
    city_packet,
    make_job,
    request,
    station_packet,
)

pytestmark = pytest.mark.django_db(transaction=True)
HEALTH = "/api/v1/admin/operations/health/"


def evidence(web, window, **selectors):
    return success(
        web.get(HEALTH, params={"window": window, "include": "first_valid_write", **selectors})
    )["window"]


def assert_first(projection, state, expected):
    assert projection["first_valid_write_state"] == state
    instant = projection["latest_first_valid_write_at"]
    assert (datetime.fromisoformat(instant) if instant is not None else None) == expected


def test_first_valid_write_is_window_bounded_and_fails_closed(
    django_user_model, monkeypatch, settings
):
    operator = account(django_user_model, "first-write", superuser=True)
    _job, attempts = seed_windows(operator, monkeypatch, settings)
    complete, _, failed, _, empty, *_ = attempts
    window = complete.window
    linked = (
        Receipt.objects.filter(
            collection_item__window_id=window.pk,
            city_revision__quality="valid",
            city_revision__value__isnull=False,
        )
        .order_by("-city_revision__created_at")
        .first()
        .city_revision
    )
    expected = linked.created_at
    pending = Run.objects.create(
        job=complete.job,
        window=window,
        actor=operator,
        executor=operator,
        reason="manual",
        error_code="budget_exhausted",
        next_retry_at=clock(),
    )

    with loopback(operator) as (web, _):
        plain = web.get(HEALTH)
        assert plain.status_code == 200
        assert plain.json()["window"] is None
        assert web.get(HEALTH, params={"include": "first_valid_write"}).json() == {
            "code": "invalid_request"
        }

        data = evidence(web, window.pk)
        assert_first(data, "known", expected)
        assert datetime.fromisoformat(data["latest_visible_fetched_at"]) == complete.fetched_at
        assert (
            datetime.fromisoformat(data["oldest_visible_pending_created_at"]) == pending.created_at
        )
        assert data["visible_pending"] == data["visible_quota_wait"] == 1
        assert data["visible_errors"] == [
            {"error_code": "budget_exhausted", "result": "", "request_state": "unsent"}
        ]
        assert_first(evidence(web, empty.window_id), "none", None)
        failed_data = evidence(web, failed.window_id)
        assert_first(failed_data, "none", None)
        assert failed_data["visible_errors"][0]["error_code"] == "timeout"

        # An incomplete historical revision sequence is not mislabeled as "none".
        CityRevision.objects.filter(pk=linked.pk).update(revision_no=2)
        assert_first(evidence(web, window.pk), "unavailable", None)


def test_first_valid_write_requires_review_permission(django_user_model, monkeypatch, settings):
    operator = account(django_user_model, "first-write-owner", superuser=True)
    _job, attempts = seed_windows(operator, monkeypatch, settings)
    diagnostics = account(django_user_model, "first-write-diagnostics")
    diagnostics.user_permissions.add(
        Permission.objects.get(content_type__app_label="accounts", codename="diagnose_operations")
    )
    with loopback(diagnostics) as (web, _):
        plain = web.get(HEALTH)
        assert plain.status_code == 200
        denied = web.get(
            HEALTH,
            params={"window": attempts[0].window_id, "include": "first_valid_write"},
        )
        assert denied.status_code == 403
        assert denied.json() in ({"code": "permission_denied"}, {"code": "use_denied"})


@pytest.fixture
def collect(django_user_model, monkeypatch, settings):
    operator = account(django_user_model, "first-write-collector", superuser=True)
    settings.S03_FIXTURE_HTTP = True
    source = Source.objects.create(
        namespace="s03.fixture", publisher="F history", collection_limits=LIMITS
    )
    monkeypatch.setattr(services, "publish", lambda _run_id: None)

    def run(job, packet, *, reason="manual", token=None):
        prior = clock() - timedelta(minutes=2)
        Run.objects.filter(job=job, reserved_at__isnull=False).update(
            reserved_at=prior, occupied_until=prior
        )
        payload = json.dumps(packet).encode()
        monkeypatch.setattr(adapters, "fetch", lambda *_: (payload, clock()))
        attempt = services.submit(operator.pk, request(job, reason=reason))
        # S03 wire packets carry no provider sequence. Inject synthetic ordered
        # candidates here and exercise the real writer, Run, Batch and Receipt.
        original = writer.revisions.Candidate
        with monkeypatch.context() as patch:
            if token is not None:
                # Emulate an adapter with verified order for the history algorithm.
                # Production S03 deliberately rejects sequence-bearing candidates.
                trusted = writer.revisions.is_authored_fixture
                patch.setattr(
                    writer.revisions,
                    "is_authored_fixture",
                    lambda product: product.pk == job.product_id or trusted(product),
                )
                patch.setattr(
                    writer.revisions,
                    "Candidate",
                    lambda data: original(data, token=token, scheme="sequence"),
                )
            services.execute(attempt.pk)
        attempt.refresh_from_db()
        return attempt

    return operator, source, run


@pytest.fixture
def missing_co(collect):
    operator, source, execute = collect
    job = make_job(operator, source)
    run = execute(job, city_packet() | {"CO": "NA"})
    assert run.result == "partial"
    initial = Receipt.objects.get(batch_id=run.batch_id, collection_item__indicator="CO")
    assert initial.collection_item.accepted and initial.outcome == "first"
    assert initial.city_revision.quality == "missing"
    return operator, execute, run, initial.city_revision.key


@pytest.mark.parametrize("disputed", [False, True])
def test_first_valid_write_uses_the_first_eligible_transition(missing_co, disputed):
    operator, execute, run, key = missing_co

    def write(value, token):
        result = execute(run.job, city_packet() | {"CO": value}, reason="review", token=token)
        assert result.status == "finished", (result.status, result.error_code)

    with loopback(operator) as (web, _):

        def health():
            return evidence(web, run.window_id, indicator="CO")

        initial = health()
        assert_first(initial, "none", None)
        assert initial["coverage"]["O"] == 1 and initial["coverage"]["V"] == 0
        write("NA", 1)
        assert key.revisions.count() == 1
        if disputed:
            write(10, 1)
            write(11, 1)
            assert key.revisions.filter(candidate=True, quality="valid").count() == 2
            event = QualityIssue.objects.get(city_key=key, code="same_version_conflict")
            detail = success(web.get(f"/api/v1/admin/quality-issues/{event.pk}/"))
            assert "correct_source" not in detail.get("evidence", {})
            assert_first(health(), "none", None)

        write(0, 2)
        head = key.revisions.get(is_current=True)
        assert head.quality == "valid" and head.value == 0
        assert key.observed_at_utc == BOUNDARY < run.fetched_at < head.created_at
        expected = None if disputed else head.created_at
        state = "none" if disputed else "known"
        assert_first(health(), state, expected)
        for token in (2, 3, 1):
            write(0, token)
        assert set(
            Receipt.objects.filter(city_revision=head).values_list("outcome", flat=True)
        ) >= {
            "duplicate",
            "watermark_advanced",
            "late",
        }
        write(1, 4)
        assert key.revisions.get(is_current=True).pk != head.pk
        assert_first(health(), state, expected)


def test_first_valid_write_ignores_writes_outside_selected_indicator(missing_co):
    operator, execute, run, _ = missing_co
    with loopback(operator) as (web, _):
        selectors = {"object_code": "123", "indicator": "AQI"}
        before = evidence(web, run.window_id, **selectors)
        key = CityObservation.objects.get(product=run.job.product, indicator="AQI")
        expected = key.revisions.get().created_at
        assert_first(before, "known", expected)
        execute(run.job, city_packet() | {"CO": "NA"}, reason="review", token=1)
        execute(run.job, city_packet() | {"CO": 0}, reason="review", token=2)
        after = evidence(web, run.window_id, **selectors)
        assert_first(after, "known", expected)
        assert (after["coverage"]["O"], after["coverage"]["V"]) == (1, 1)
        co = evidence(web, run.window_id, object_code="123", indicator="CO")
        assert_first(
            co, "known", CityRevision.objects.get(key__indicator="CO", is_current=True).created_at
        )


@pytest.mark.parametrize("truncated", [False, True])
def test_health_rechecks_original_run_page_at_session_finish(collect, monkeypatch, truncated):
    operator, source, execute = collect
    if truncated:
        codes = [f"A{i:03}" for i in range(8)]
        job = make_job(operator, source, "S", expected_codes=codes)
        run = execute(job, station_packet(job, source, codes))
        selectors = {}
    else:
        job = make_job(operator, source, "C")
        run = execute(job, city_packet())
        selectors = {"object_code": "123", "indicator": "AQI"}

    with loopback(operator) as (web, _):
        params = {"window": run.window_id, "include": "first_valid_write", **selectors}
        before = success(web.get(HEALTH, params=params))["window"]
        assert before["latest_visible_fetched_at"] is not None
        assert before["first_valid_write_page_truncated"] is truncated
        finish = SessionCheck.finish

        def loses_ledger(session, relations):
            now = finish(session, relations)
            type(run.batch).objects.filter(pk=run.batch_id).update(redacted=True)
            return now

        monkeypatch.setattr(SessionCheck, "finish", loses_ledger)
        denied = web.get(HEALTH, params=params)
        assert denied.status_code == 403 and denied.json() == {"code": "use_denied"}


def test_first_valid_write_proves_station_epoch_through_accepted_receipt(collect):
    operator, source, execute = collect
    job = make_job(operator, source, "S", expected_codes=["A001", "B002"])
    run = execute(job, station_packet(job, source))
    assert run.result == "new"
    receipt = Receipt.objects.get(
        batch_id=run.batch_id, collection_item__object_code="A001", collection_item__indicator="CO"
    )
    sibling = Receipt.objects.get(
        batch_id=run.batch_id, collection_item__object_code="B002", collection_item__indicator="CO"
    )
    assert receipt.station_revision.key.site_epoch_id != sibling.station_revision.key.site_epoch_id
    with loopback(operator) as (web, _):
        selectors = {"object_code": "A001", "indicator": "CO"}
        first = evidence(web, run.window_id, **selectors)
        assert_first(first, "known", receipt.station_revision.created_at)
        assert datetime.fromisoformat(first["coverage"]["latest_valid_at"]) == BOUNDARY
        receipt.delete()  # Inject loss of the accepted item's lineage, not loss of the key.
        assert_first(evidence(web, run.window_id, **selectors), "unavailable", None)
        assert_first(
            evidence(web, run.window_id, object_code="B002", indicator="CO"),
            "known",
            sibling.station_revision.created_at,
        )
