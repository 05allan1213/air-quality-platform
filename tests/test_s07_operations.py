"""S07 operator discovery, import ordering and trend accounting with F/I fixtures."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from collection import adapters, services
from collection.models import Job, Run, WorkWindow
from django.contrib.auth.models import Permission
from observations import history, import_uci
from observations.models import CityIdentifier, ImportAttempt, Source, StagedInput
from observations.policy import clock
from observations.uci_catalog import register_uci
from psycopg.types.range import TimestamptzRange
from s02_support import BOUNDARY, START, observe_db
from s05_http import loopback
from s06_witness import witness
from s07_contract import Witness

from tests.collection.test_collection_postgres import LIMITS, city_packet, make_job, request

pytestmark = pytest.mark.django_db(transaction=True)
ADMIN = "/api/v1/admin/"
TRENDS = ADMIN + "operations/trends/"
HISTORY = ADMIN + "history-imports/"
BOUNDS = {"start": "2024-01-02", "end": "2024-01-05"}


@pytest.fixture
def http_witness(request):
    observed = Witness()
    yield observed
    request.node.user_properties.append(("s07_http_contract", json.dumps(observed.receipt())))


def success(response):
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()


def assign(user, label, code):
    user.user_permissions.add(Permission.objects.get(content_type__app_label=label, codename=code))


def account(users, suffix, *, superuser=False):
    return users.objects.create_user(
        f"s07-operations-{suffix}", password="s05-test-only", is_superuser=superuser
    )


def seed_windows(operator, monkeypatch, settings):
    settings.S03_FIXTURE_HTTP = True
    source = Source.objects.create(
        namespace="s03.fixture", publisher="F lifecycle", collection_limits=LIMITS
    )
    job = make_job(operator, source)
    job.product.source_timezone = "Asia/Shanghai"
    job.product.save(update_fields=["source_timezone"])
    monkeypatch.setattr(services, "publish", lambda _run_id: None)
    replies = []

    def fetch(*_args):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply).encode(), clock()

    monkeypatch.setattr(adapters, "fetch", fetch)

    def run(target, reply, selected_job=job):
        # Move only the synthetic quota history so no wall-clock sleep is required.
        prior = clock() - timedelta(minutes=2)
        Run.objects.filter(job=job, reserved_at__isnull=False).update(
            reserved_at=prior, occupied_until=prior
        )
        replies.append(reply)
        attempt = services.submit(operator.pk, request(selected_job, target=target))
        services.execute(attempt.pk)
        attempt.refresh_from_db()
        assert not replies
        return attempt

    complete_at = BOUNDARY + timedelta(hours=14)
    partial_at = BOUNDARY + timedelta(hours=15)
    zone = ZoneInfo(job.product.source_timezone)
    complete = run(complete_at, city_packet(at=complete_at.astimezone(zone)))
    subset = city_packet(at=partial_at.astimezone(zone))
    del subset["O3"]
    partial = run(partial_at, subset)
    # The partial window ends at local midnight and belongs to January 2.
    failed = run(BOUNDARY + timedelta(hours=13), adapters.WireError("timeout"))
    coalesced = services.submit(operator.pk, request(job, target=complete_at))
    services.execute(coalesced.pk)
    coalesced.refresh_from_db()
    empty = run(BOUNDARY + timedelta(hours=17), city_packet(at=partial_at.astimezone(zone)))
    unlisted = Job.objects.create(
        product=job.product, city=job.city, executor=operator, profile=job.profile, enabled=True
    )
    no_roster_at = BOUNDARY + timedelta(hours=19)
    no_roster = run(no_roster_at, city_packet(at=no_roster_at.astimezone(zone)), unlisted)
    assert complete.window.closed_at and complete.result == "new"
    assert partial.result == "partial" and not partial.window.closed_at
    assert failed.window.result == "failed" and failed.next_retry_at
    assert coalesced.status == "coalesced" and coalesced.window_id == complete.window_id
    assert empty.result == "no_new" and empty.request_state == "responded"
    assert no_roster.window.expected is None
    # Seed one terminal retry for the failed window. It shares its canonical business window.
    retry = Run.objects.create(
        job=job,
        window_id=failed.window_id,
        actor=operator,
        executor=operator,
        reason="retry",
        predecessor=failed,
        attempt=2,
        status="failed",
        error_code="timeout",
    )
    assert WorkWindow.objects.filter(product=job.product).count() == 5
    # Deterministic PG-clock-relative queue and execution durations. The coalesced
    # delivery has no start, while the retry intentionally has no finish.
    at = datetime(2024, 1, 2, 17, tzinfo=UTC)
    for index, attempt in enumerate(
        (complete, partial, failed, coalesced, empty, no_roster, retry)
    ):
        created = at + timedelta(minutes=index * 10)
        Run.objects.filter(pk=attempt.pk).update(
            created_at=created,
            started_at=None if attempt.pk == coalesced.pk else created + timedelta(seconds=3),
            finished_at=None if attempt.pk == retry.pk else created + timedelta(seconds=8),
            scheduled_for=created - timedelta(seconds=1) if attempt.pk == complete.pk else None,
        )
    return job, (complete, partial, failed, coalesced, empty, no_roster, retry)


LEDGER_SQL = """
WITH bins AS (
    SELECT w.id, w.result, w.expected,
           ((w.target_end - interval '1 microsecond') AT TIME ZONE 'Asia/Shanghai')::date AS day
    FROM collection_workwindow w WHERE w.product_id = %s
), cells AS (
    SELECT b.day, b.id, i.item_key,
           bool_or(i.status = 'rejected' OR current_row.id IS NOT NULL) AS received,
           bool_or(current_row.quality = 'valid' AND NOT obs.disputed AND NOT obs.retired) AS valid
    FROM bins b JOIN collection_runitem i ON i.window_id = b.id
    LEFT JOIN observations_receipt rc ON rc.collection_item_id = i.id
    LEFT JOIN observations_cityrevision history_row ON history_row.id = rc.city_revision_id
    LEFT JOIN observations_cityobservation obs ON obs.id = history_row.key_id
    LEFT JOIN observations_cityrevision current_row ON current_row.key_id = obs.id AND current_row.is_current
    WHERE (b.expected IS NULL OR b.expected ? i.item_key)
      AND (%s = '' OR i.indicator = %s)
    GROUP BY b.day, b.id, i.item_key
), firsts AS (
    SELECT DISTINCT b.id FROM bins b JOIN collection_runitem i ON i.window_id = b.id AND i.accepted
    JOIN observations_receipt rc ON rc.collection_item_id = i.id AND rc.outcome = 'first'
    WHERE (%s = '' OR i.indicator = %s)
)
SELECT b.day, count(*) AS windows, count(*) FILTER (WHERE b.expected IS NULL) AS unknown,
       CASE WHEN bool_or(b.expected IS NULL) THEN NULL ELSE
         (SELECT count(*) FROM bins x CROSS JOIN LATERAL jsonb_each(x.expected) AS c(k,v)
          WHERE x.day = b.day AND (%s = '' OR v ->> 2 = %s)) END AS e,
       (SELECT count(*) FROM cells c WHERE c.day = b.day AND c.received) AS o,
       (SELECT count(*) FROM cells c WHERE c.day = b.day AND c.valid) AS v,
       count(firsts.id) AS first_windows
FROM bins b LEFT JOIN firsts ON firsts.id = b.id
GROUP BY b.day ORDER BY b.day
"""
TERMINAL_SQL = """
SELECT ((w.target_end - interval '1 microsecond') AT TIME ZONE 'Asia/Shanghai')::date AS day,
       count(*), count(*) FILTER (WHERE r.request_state = 'responded'),
       count(r.started_at - r.created_at), avg(extract(epoch FROM r.started_at - r.created_at)),
       count(r.finished_at - r.started_at), avg(extract(epoch FROM r.finished_at - r.started_at)),
       count(r.scheduled_for), count(r.started_at - r.scheduled_for),
       avg(extract(epoch FROM r.started_at - r.scheduled_for))
FROM collection_run r JOIN collection_workwindow w ON w.id = r.window_id
WHERE w.product_id = %s AND r.status IN ('finished','failed','paused','expired','coalesced')
  AND (%s::bigint IS NULL OR r.job_id = %s)
GROUP BY day ORDER BY day
"""


def compare_coverage(product, data, indicator=""):
    with observe_db() as db, db.cursor() as sql:
        sql.execute(LEDGER_SQL, [product, *([indicator] * 6)])
        expected = {row[0].isoformat(): tuple(row[1:]) for row in sql.fetchall()}
    for bucket in data["buckets"]:
        coverage = bucket["coverage"]
        first = bucket["first_observation_window_rate"]
        values = expected.get(bucket["date"], (0, 0, 0, 0, 0, 0))
        assert (
            bucket["window_count"],
            coverage["unknown_E_windows"],
            coverage["E"],
            coverage["O"],
            coverage["V"],
            first["numerator"],
        ) == values
        count, _unknown, e, o, v, new = values
        assert first == {
            "numerator": new,
            "denominator": count,
            "ratio": new / count if count else None,
        }
        assert coverage["received"]["ratio"] == (o / e if e else None)
        assert coverage["valid"]["ratio"] == (v / e if e else None)
        assert bucket["source_publication_delay"] is None


def compare_attempts(product, data, job_id=None):
    with observe_db() as db, db.cursor() as sql:
        sql.execute(TERMINAL_SQL, [product, job_id, job_id])
        expected = {row[0].isoformat(): tuple(row[1:]) for row in sql.fetchall()}
    for bucket in data["buckets"]:
        row = expected.get(bucket["date"], (0, 0, 0, None, 0, None, 0, 0, None))
        total, responded, queue_n, queue_avg, exec_n, exec_avg, sched_n, sched_known, sched_avg = (
            row
        )
        assert bucket["response_attempt_rate"] == {
            "numerator": responded,
            "denominator": total,
            "ratio": responded / total if total else None,
        }
        for label, samples, known, avg in (
            ("queue_wait", total, queue_n, queue_avg),
            ("execution", total, exec_n, exec_avg),
            ("schedule_delay", sched_n, sched_known, sched_avg),
        ):
            assert bucket[label] == {
                "sample_count": samples,
                "known_count": known,
                "mean_seconds": float(avg) if samples and known == samples else None,
            }


def test_write_days_are_not_window_or_fetch_days(django_user_model, monkeypatch, settings):
    from observations.models import CityRevision, Receipt

    operator = account(django_user_model, "write-days", superuser=True)
    job, (first, partial, *_, other, _retry) = seed_windows(operator, monkeypatch, settings)
    # Move only this test's revision clocks across a local midnight, far from the observed dates.
    before = datetime(2024, 2, 1, 15, 59, tzinfo=UTC)
    keys = CityRevision.objects.filter(key__product=job.product)
    keys.update(created_at=before)
    one = Receipt.objects.get(batch=first.batch, collection_item__indicator="CO")
    keys.filter(pk=one.city_revision_id).update(created_at=before + timedelta(minutes=2))
    eligible = Receipt.objects.filter(city_revision__key__product=job.product, outcome="first")
    assert eligible.filter(batch=other.batch).exists() and other.job_id != job.pk
    query = dict(product=job.product_id, scope="synthetic", start="2024-02-01", end="2024-02-04")
    with loopback(operator) as (web, _):

        def verify(extra, counts, *, empty_visible=False):
            data = success(web.get(TRENDS, params=query | extra | {"metric": "writes"}))
            assert data["write_anchor"] == "revision_created_at"
            assert [
                (b["date"], b["new_keys"], b["source_revisions"]) for b in data["write_buckets"]
            ] == [
                ("2024-02-01", counts[0], 0),
                ("2024-02-02", counts[1], 0),
            ] + ([("2024-02-03", 0, 0)] if empty_visible else [])
            assert "buckets" not in data

        legacy = success(web.get(TRENDS, params=query))
        assert legacy["write_metric"] == "writes" and "write_buckets" not in legacy
        assert all(b["window_count"] == 0 for b in legacy["buckets"])

        verify({}, (eligible.count() - 1, 1), empty_visible=True)
        # This fixture city's identifier ended in January: a specific Job/object may see
        # its February writes but not an unrelated empty February day through that identity.
        verify({"job": job.pk}, (eligible.filter(collection_item__run__job=job).count() - 1, 1))
        verify(
            {"object_code": "123", "indicator": "CO"},
            (eligible.filter(collection_item__indicator="CO").count() - 1, 1),
        )
        # A redacted original cannot add to any day, even though its revision remains in PG.
        type(partial.batch).objects.filter(pk=partial.batch_id).update(redacted=True)
        verify({}, (eligible.exclude(batch=partial.batch).count() - 1, 1), empty_visible=True)


def test_write_days_count_source_revision_not_rereads_or_hidden_lineage(
    django_user_model, monkeypatch, settings
):
    from copy import copy

    from observations.models import CityRevision, Receipt

    operator = account(django_user_model, "write-lineage", superuser=True)
    job, (first, *_) = seed_windows(operator, monkeypatch, settings)
    origin = Receipt.objects.get(batch=first.batch, collection_item__indicator="CO")
    previous = origin.city_revision
    previous.is_current = False
    previous.save(update_fields=["is_current"])
    changed = copy(previous)
    changed.pk = None
    changed.revision_no += 1
    changed.kind, changed.is_current, changed.source_token = "source_revision", True, 2
    changed.value = 0  # valid zero; the next revision really changed
    changed.save(force_insert=True)
    at = datetime(2024, 2, 1, 16, tzinfo=UTC)
    CityRevision.objects.filter(pk__in=(previous.pk, changed.pk)).update(created_at=at)

    def receipt(ordinal, outcome):
        return Receipt.objects.create(
            batch=first.batch,
            city_revision=changed,
            collection_item=origin.collection_item,
            ordinal=ordinal,
            rule_version=1,
            source_token=2,
            outcome=outcome,
        )

    receipt(9001, "content_changed")
    receipt(9002, "duplicate")
    query = dict(
        product=job.product_id,
        scope="synthetic",
        start="2024-02-02",
        end="2024-02-03",
        metric="writes",
    )
    with loopback(operator) as (web, _):

        def verify(revisions):
            data = success(web.get(TRENDS, params=query))
            assert data["write_buckets"] == [
                {"date": "2024-02-02", "new_keys": 1, "source_revisions": revisions}
            ]

        verify(1)
        receipt(9003, "content_changed")  # an ambiguous producer is not an attributable write
        verify(0)


def test_v17_trends_match_independent_sql(
    django_user_model, monkeypatch, settings, record_property, http_witness
):
    operator = account(django_user_model, "trends", superuser=True)
    job, _attempts = seed_windows(operator, monkeypatch, settings)
    product = job.product
    query = {"product": product.pk, "scope": "synthetic", **BOUNDS}
    with loopback(operator) as (web, _):
        web.event_hooks["response"].append(http_witness.inspect)
        full = success(web.get(TRENDS, params=query))
        compare_coverage(product.pk, full)
        compare_attempts(product.pk, full)
        assert [row["window_count"] for row in full["buckets"]] == [3, 2, 0]
        assert full["buckets"][0]["window_results"] == {"new": 1, "partial": 1, "failed": 1}
        assert full["buckets"][1]["window_results"]["no_new"] == 1
        assert full["buckets"][1]["coverage"]["E"] is None
        over = web.get(TRENDS, params=query | {"end": "2024-03-01"})
        assert over.status_code == 400 and over.json() == {"code": "query_too_large"}

        # Exact selectors still produce their own coverage; navigation across
        # supported fields does not narrow the administrative role.
        partial = success(
            web.get(TRENDS, params=query | {"object_code": "123", "indicator": "AQI"})
        )
        compare_coverage(product.pk, partial, indicator="AQI")
        assert all(row["partially_authorized_windows"] == 0 for row in partial["buckets"])
        hidden = web.get(TRENDS, params=query | {"product": product.pk + 9000})
        assert hidden.status_code == 403 and hidden.json() == {"code": "use_denied"}
        witness(
            record_property,
            pg_at=clock(),
            full_buckets=full["buckets"],
            partial_buckets=partial["buckets"],
            unregistered=hidden.status_code,
        )


def test_trends_use_product_dates_and_preserve_empty_buckets(
    django_user_model, monkeypatch, settings
):
    operator = account(django_user_model, "mixed-days", superuser=True)
    job, _ = seed_windows(operator, monkeypatch, settings)
    product = job.product
    query = {
        "product": product.pk,
        "scope": "synthetic",
        "start": "2024-01-02",
        "end": "2024-01-06",
    }
    with loopback(operator) as (web, _):
        response = success(web.get(TRENDS, params=query))
        assert (response["start"], response["end"]) == (query["start"], query["end"])
        assert [(d["date"], d["window_count"]) for d in response["buckets"]] == [
            ("2024-01-02", 3),
            ("2024-01-03", 2),
            ("2024-01-04", 0),
            ("2024-01-05", 0),
        ]
        assert response["buckets"][2]["coverage"]["valid"] == {
            "numerator": 0,
            "denominator": 0,
            "ratio": None,
        }
        narrower = success(
            web.get(TRENDS, params=query | {"start": "2024-01-03", "end": "2024-01-05"})
        )
        assert narrower["buckets"] == response["buckets"][1:3]


def test_trend_and_ledger_filter_the_frozen_job_indicator(django_user_model, settings, monkeypatch):
    from collection.registration import install

    from tests.collection.test_cnemc_jobs import manifest, submit

    settings.CNEMC_FIXTURE_HTTP = True
    operator = account(django_user_model, "frozen-indicator", superuser=True)
    config = manifest("city-live-hour")
    config["jobs"][0]["executor"] = operator.pk
    job = Job.objects.get(pk=install(operator.pk, config)["jobs"][0])
    monkeypatch.setattr(services, "publish", lambda _: None)
    services.change_job(operator.pk, job.pk, "resume")
    at = clock().replace(minute=0, second=0, microsecond=0)
    run = submit(job, operator, at=at)
    day = at.astimezone(ZoneInfo(job.product.source_timezone)).date()
    query = {
        "scope": "synthetic",
        "product": job.product_id,
        "job": job.pk,
        "start": day.isoformat(),
        "end": (day + timedelta(days=1)).isoformat(),
    }
    with loopback(operator) as (web, _):
        inside = query | {"indicator": "AQI"}
        outside = query | {"indicator": "PM2.5"}
        assert success(web.get(TRENDS, params=inside))["buckets"][0]["window_count"] == 1
        hidden = web.get(TRENDS, params=outside)
        assert hidden.status_code == 403 and hidden.json() == {"code": "use_denied"}
        for path, key in (("collection-windows", run.window_id), ("collection-runs", str(run.pk))):
            route = ADMIN + path + "/"
            assert [r["id"] for r in success(web.get(route, params=inside))["results"]] == [key]
            assert success(web.get(route, params=outside))["results"] == []


def test_trend_and_ledger_keep_authorized_cells_from_historical_site_epoch(
    django_user_model, settings, monkeypatch
):
    from collection.adapters import cnemc
    from collection.registration import install
    from observations.models import Batch, City, SiteEpoch, SourceReference

    from tests.collection.test_cnemc_jobs import manifest, submit

    settings.CNEMC_FIXTURE_HTTP = True
    operator = account(django_user_model, "historical-site-epoch")
    for code in ("manage_collection", "run_collection", "review_observation"):
        assign(operator, "observations", code)
    assign(operator, "accounts", "diagnose_operations")
    config = manifest("station-city-hour")
    config["jobs"][0].update(
        executor=operator.pk,
        selection={"mode": "all"},
        expected={"F-01": ["AQI"]},
        roster_basis="F",
    )
    job = Job.objects.get(pk=install(operator.pk, config)["jobs"][0])
    monkeypatch.setattr(services, "publish", lambda _: None)
    services.change_job(operator.pk, job.pk, "resume")
    at = clock().replace(minute=0, second=0, microsecond=0)
    run = submit(job, operator, at=at)
    old = SiteEpoch.objects.get(station__stationidentifier__code="F-01")
    assert run.window.expected == {
        f"{old.pk}/{at.isoformat()}/AQI": ["F-01", at.isoformat(), "AQI"]
    }
    packet = dict(
        StationCode="F-01",
        PositionName="F-01",
        CityCode=0,
        Area="F City",
        TimePoint=at.astimezone(ZoneInfo(cnemc.TIMEZONE)).isoformat(),
        AQI=40,
    )
    body = json.dumps([packet, packet | {"StationCode": "F-02", "Area": "Wrong city"}]).encode()
    monkeypatch.setattr(cnemc, "fetch", lambda *_args, **_kwargs: (body, clock()))
    services.execute(run.pk)
    # The hour started at this site. Its next epoch belongs to a different city.
    cutoff = at + timedelta(minutes=30)
    old.active_period = TimestamptzRange(old.active_period.lower, cutoff)
    old.save(update_fields=["active_period"])
    other = City.objects.create(source=job.product.source, name="new F city", geography="other")
    SiteEpoch.objects.create(
        station=old.station,
        city=other,
        active_period=TimestamptzRange(cutoff, None),
        name="new F site",
        location_evidence="F",
        certainty="confirmed",
    )
    day = at.astimezone(ZoneInfo(job.product.source_timezone)).date()
    query = {
        "scope": "synthetic",
        "product": job.product_id,
        "job": job.pk,
        "start": day.isoformat(),
        "end": (day + timedelta(days=1)).isoformat(),
    }
    with loopback(operator) as (web, _):

        def rows(path, filters):
            return [
                r["id"] for r in success(web.get(ADMIN + path + "/", params=filters))["results"]
            ]

        all_cells = success(web.get(TRENDS, params=query))["buckets"][0]
        assert all_cells["window_count"] == all_cells["coverage"]["E"] == 1
        assert all_cells["coverage"]["O"] == all_cells["coverage"]["V"] == 1
        inside = query | {"object_code": "F-01", "indicator": "AQI"}
        for filters, expected in ((inside, 1), (inside | {"indicator": "O3"}, 0)):
            bucket = success(web.get(TRENDS, params=filters))["buckets"][0]
            assert (bucket["window_count"], bucket["coverage"]["E"]) == (1, expected)
            assert rows("collection-windows", filters) == [run.window_id]
            assert rows("collection-runs", filters) == [str(run.pk)]
        unverified = SourceReference.objects.create(
            source=job.product.source,
            dataset="Old station exact packet",
            version="old-fixture-v1",
            scope="Not a station operations dataset",
            checked_on=day,
        )
        hidden_batch = Batch.objects.create(
            product=job.product,
            profile=job.profile,
            source_reference=unverified,
        )
        hidden = Run.objects.create(
            job=job,
            window=run.window,
            batch=hidden_batch,
            source_reference=unverified,
            endpoint="A04",
            reason="manual",
            actor=operator,
            executor=operator,
            status="failed",
            request_state="responded",
            reserved_at=at,
            error_code="hidden_old_run",
        )
        partial = success(web.get(TRENDS, params=inside))["buckets"][0]
        assert partial["partially_authorized_windows"] == 1 and partial["coverage"]["E"] is None
        assert partial["terminal_attempt_states"] == partial["window_results"] == {}
        assert rows("collection-windows", inside) == [run.window_id]
        assert rows("collection-runs", inside) == [str(run.pk)]
        detail = success(web.get(f"{ADMIN}collection-runs/{run.pk}/"))
        assert [row["id"] for row in detail["runs"]] == [str(run.pk)]
        assert sorted(row["code"] for row in detail["quality_issues"]) == [
            "city_mismatch",
            *(["missing_key"] * 6),
        ]
        assert len(detail["receipts"]) == 1
        assert detail["coverage"]["O"] == detail["coverage"]["V"] == 1
        assert "hidden_old_run" not in str(detail) and detail["result"] is None
        assert web.get(f"{ADMIN}collection-runs/{hidden.pk}/").status_code == 403
        catalog_params = {key: value for key, value in query.items() if key != "job"}
        products = success(
            web.get(ADMIN + "catalog/products/", params=catalog_params | {"purpose": "ledger"})
        )["results"]
        assert [row["product"] for row in products] == [job.product_id]


def test_original_beijing_batch_does_not_open_formal_management_ledger(django_user_model):
    from collection.cnemc_jobs import PROFILE
    from observations.models import Batch, City, Product, QualityIssue

    operator = account(django_user_model, "formal-old-exact", superuser=True)
    source = Source.objects.create(namespace="cnemc", publisher="F legacy Beijing metadata")
    product = Product.objects.create(
        source=source,
        code="city-live-hour",
        family="C",
        shape="C",
        level="city",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    city = City.objects.create(source=source, name="Beijing fixture", geography="110000")
    job = Job.objects.create(
        product=product,
        city=city,
        executor=operator,
        profile=PROFILE,
        changed_by=operator,
        selection={"mode": "all"},
    )
    at = datetime(2026, 11, 22, 9, tzinfo=UTC)
    window = WorkWindow.objects.create(
        product=product,
        scope_key=f"city:{city.pk}",
        profile=PROFILE,
        target_start=at,
        target_end=at + timedelta(hours=1),
        selection=job.selection,
    )
    batch = Batch.objects.create(product=product, profile=PROFILE)
    run = Run.objects.create(
        pk="4592102d-dcf2-4fe0-b8a6-1399c154c2d9",
        job=job,
        window=window,
        batch=batch,
        endpoint="A03",
        reason="manual",
        actor=operator,
        executor=operator,
        status="finished",
        request_state="responded",
        reserved_at=datetime(2026, 11, 22, 9, 30, 18, tzinfo=UTC),
        fetched_at=datetime(2026, 11, 22, 9, 30, 19, 647191, UTC),
    )
    QualityIssue.objects.create(
        product=product,
        run=run,
        batch=batch,
        code="identity_unresolved",
        scope={
            "geography": "110000",
            "object_code": "110000",
            "indicator": "*",
            "start": "2026-11-22",
            "end": "2026-11-23",
        },
    )
    args = {"product": product.pk, "scope": "formal", "start": "2026-11-22", "end": "2026-11-23"}
    with loopback(operator) as (web, _):
        for path in ("collection-runs/", "collection-windows/"):
            assert success(web.get(ADMIN + path, params=args))["results"] == []
        for path in (f"collection-runs/{run.pk}/", f"collection-windows/{window.pk}/"):
            response = web.get(ADMIN + path)
            assert response.status_code == 403 and response.json() == {"code": "use_denied"}
        for purpose in ("ledger", "operations", "quality"):
            assert (
                success(web.get(ADMIN + "catalog/products/", params=args | {"purpose": purpose}))[
                    "results"
                ]
                == []
            )
        response = web.get(TRENDS, params=args)
        assert response.status_code == 403 and response.json() == {"code": "use_denied"}


def test_shared_window_counts_only_selected_job_attempts(django_user_model, monkeypatch, settings):
    operator = account(django_user_model, "shared-job-trend", superuser=True)
    job, (first, *_) = seed_windows(operator, monkeypatch, settings)
    other = Job.objects.create(
        product=job.product,
        city=job.city,
        executor=operator,
        profile=job.profile,
        enabled=True,
        expected_codes=job.expected_codes,
        roster_basis=job.roster_basis,
    )
    # This job's only request joins the completed window without starting a fetch.
    shared = services.submit(operator.pk, request(other, target=first.window.target_start))
    assert shared.window_id == first.window_id and shared.status == "coalesced"
    query = {"scope": "synthetic", "product": job.product_id, **BOUNDS}
    with loopback(operator) as (web, _):
        for selected in (None, job, other):
            filters = query | ({"job": selected.pk} if selected else {})
            trend = success(web.get(TRENDS, params=filters))
            compare_attempts(job.product_id, trend, selected.pk if selected else None)
            if selected == other:
                rows = success(web.get(ADMIN + "collection-runs/", params=filters))["results"]
                assert [r["id"] for r in rows] == [str(shared.pk)]
                bucket = trend["buckets"][0]
                assert (
                    bucket["window_count"]
                    == bucket["first_observation_window_rate"]["numerator"]
                    == 1
                )
                assert bucket["window_results"] == {"new": 1}
                assert tuple(bucket["coverage"][f] for f in ("E", "O", "V")) == (7, 7, 7)
                assert bucket["terminal_attempt_states"] == {"coalesced": 1}
                assert bucket["response_attempt_rate"] == {
                    "numerator": 0,
                    "denominator": 1,
                    "ratio": 0,
                }


def page_request(web, link, **params):
    url = urlsplit(link)
    return web.get(url.path, params=dict(parse_qsl(url.query)) | params)


def test_admin_discovery_filters_before_paging_and_links(
    django_user_model, monkeypatch, settings, http_witness
):
    operator = account(django_user_model, "workbench", superuser=True)
    job, attempts = seed_windows(operator, monkeypatch, settings)
    CityIdentifier.objects.filter(city=job.city).update(active_period=TimestamptzRange(START, None))
    hidden_product = Source.objects.create(namespace="s07.discovery.hidden", publisher="F hidden")
    hidden_job = make_job(operator, hidden_product)
    assert Job.objects.count() == 3
    with loopback(operator) as (web, _):
        web.event_hooks["response"].append(http_witness.inspect)
        route = ADMIN + "collection-jobs/"
        jobs = success(web.get(route, params={"scope": "synthetic", "page_size": 1}))
        assert jobs["results"][0]["id"] == attempts[5].job_id
        job_cursor = jobs["page"]["next_cursor"]
        second = success(
            web.get(route, params={"scope": "synthetic", "page_size": 1, "cursor": job_cursor})
        )
        assert second["page"]["next_cursor"] is None
        (_job,) = second["results"]
        assert _job["id"] == job.pk
        assert success(web.get(_job["links"]["detail"]))["job"] == job.pk
        runs = success(page_request(web, _job["links"]["runs"], page_size=1))
        cursor = runs["page"]["next_cursor"]
        next_page = success(page_request(web, _job["links"]["runs"], page_size=1, cursor=cursor))
        assert runs["results"][0]["id"] != next_page["results"][0]["id"]
        assert success(web.get(runs["results"][0]["links"]["detail"]))["runs"]
        windows = success(web.get(_job["links"]["windows"]))
        assert len(windows["results"]) == 4
        window = windows["results"][0]
        assert success(web.get(window["links"]["detail"]))["window_id"] == window["id"]
        (event,) = success(web.get(window["links"]["quality_issues"]))["results"]
        assert event["code"] == "outside_target" and event["window"] == window["id"]
        assert "disposition" not in window["links"]
        wrong = page_request(web, _job["links"]["runs"], page_size=2, cursor=cursor)
        assert wrong.status_code == 400 and wrong.json() == {"code": "invalid_cursor"}
        assert {row["id"] for row in success(web.get(_job["links"]["runs"]))["results"]} == {
            str(attempt.pk) for attempt in attempts if attempt.job_id == job.pk
        }
        route = ADMIN + "collection-windows/"
        query = {"scope": "synthetic", "product": hidden_job.product_id}
        assert success(web.get(route, params=query)) == success(
            web.get(route, params=query | {"product": hidden_job.product_id + 9999})
        )

        # A cursor may resume after an edit, but a disposed window and its
        # attempts must be absent before pagination.
        hidden_window_id = next_page["results"][0]["window"]
        WorkWindow.objects.filter(pk=hidden_window_id).update(disposed=True)
        saved = success(page_request(web, _job["links"]["runs"], page_size=1, cursor=cursor))
        assert all(row["window"] != hidden_window_id for row in saved["results"])
        visible = success(web.get(route, params=query | {"product": job.product_id}))
        assert len(visible["results"]) == 4
        assert all(row["id"] != hidden_window_id for row in visible["results"])


def registered_stage(user, product):
    return StagedInput.objects.create(
        product=product,
        source_reference_id=product.source_reference_id,
        owner=user,
        state="ready",
        expires_at=clock() + timedelta(minutes=10),
        volume_generation=uuid4(),
    )


def import_payload(stage):
    return {
        "profile": import_uci.PROFILE,
        "stage_id": str(stage.pk),
        "reason": "historical_verification",
    }


def test_history_status_is_owned_or_reviewed_and_does_not_expose_staging(
    django_user_model, monkeypatch, http_witness
):
    admin = account(django_user_model, "history-owner-admin", superuser=True)
    a = account(django_user_model, "history-a")
    b = account(django_user_model, "history-b")
    reviewer = account(django_user_model, "history-reviewer")
    for user in (a, b):
        assign(user, "observations", "import_history")
    assign(reviewer, "observations", "review_observation")
    product = register_uci(admin.pk)
    staged = registered_stage(a, product)
    other = registered_stage(b, product)
    ImportAttempt.objects.create(
        product=product,
        actor=b,
        stage=other,
        state="failed",
        error_code="F_RESTRICTED",
        reason="synthetic",
    )

    def unconfirmed(attempt):
        ImportAttempt.objects.filter(pk=attempt.pk).update(dispatch="unconfirmed")
        return str(attempt.pk), "unconfirmed"

    monkeypatch.setattr(history, "publish", unconfirmed)
    with loopback(a) as (web, _):
        web.event_hooks["response"].append(http_witness.inspect)
        receipt = web.post(HISTORY, json=import_payload(staged))
        assert receipt.status_code == 503 and receipt.json()["code"] == "dispatch_unconfirmed"
        posting = receipt.json()["attempt_id"]
        assert web.post(HISTORY, json=import_payload(staged)).status_code == 403
        page = success(web.get(HISTORY, params={"page_size": 1}))
        assert [row["id"] for row in page["results"]] == [posting]
        assert page["page"]["next_cursor"] is None
        status = success(web.get(page["results"][0]["links"]["detail"]))
        assert status["state"] == "pending" and status["dispatch"] == "unconfirmed"
        assert str(staged.pk) not in str(status) and str(staged.volume_generation) not in str(
            status
        )
        assert web.get(f"{HISTORY}{other.importattempt.pk}/").status_code == 403
    # Inject the F dispatch success at the broker boundary without importing source data.
    from observations.tasks import process_history

    def sent(*, args, task_id, retry):
        assert args == [task_id] and not retry
        assert ImportAttempt.objects.get(pk=task_id, actor=b).state == "pending"

    monkeypatch.undo()
    monkeypatch.setattr(process_history, "apply_async", sent)
    ImportAttempt.objects.filter(stage=other).delete()
    with loopback(b) as (web, _):
        web.event_hooks["response"].append(http_witness.inspect)
        accepted = web.post(HISTORY, json=import_payload(other))
        assert accepted.status_code == 202
        assert ImportAttempt.objects.get(pk=accepted.json()["attempt_id"]).dispatch == "sent"
    with loopback(reviewer) as (web, _):
        web.event_hooks["response"].append(http_witness.inspect)
        page = success(web.get(HISTORY))
        assert {row["id"] for row in page["results"]} == {posting, accepted.json()["attempt_id"]}
        assert "F_RESTRICTED" not in str(page)
        reviewer.user_permissions.clear()
        assert web.get(f"{HISTORY}{posting}/").status_code == 403


@pytest.mark.parametrize("mutation", ["stage_expired", "account_disabled"])
def test_history_enqueue_rechecks_winning_pg_commit(
    django_user_model, monkeypatch, mutation, record_property
):
    admin = account(django_user_model, "race-admin", superuser=True)
    operator = account(django_user_model, "racing-importer")
    assign(operator, "observations", "import_history")
    product = register_uci(admin.pk)
    staged = registered_stage(operator, product)
    entered, resume = Event(), Event()
    gate = "source_product" if mutation == "stage_expired" else "lock_users_and_groups"
    original = getattr(history, gate)
    attempted_publication = []

    def pause(*args):
        entered.set()
        assert resume.wait(4)
        return original(*args)

    monkeypatch.setattr(history, gate, pause)
    monkeypatch.setattr(history, "publish", lambda row: attempted_publication.append(row.pk))
    with loopback(operator) as (web, _), ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(web.post, HISTORY, json=import_payload(staged))
        try:
            assert entered.wait(4)
            if mutation == "stage_expired":
                StagedInput.objects.filter(pk=staged.pk).update(expires_at=clock())
            else:
                django_user_model.objects.filter(pk=operator.pk).update(is_active=False)
            committed = clock()
        finally:
            resume.set()
        answer = response.result(timeout=10)
        assert answer.status_code == 403, answer.text
        assert answer.json() == {
            "code": "use_denied" if mutation == "stage_expired" else "not_authenticated"
        }
    with observe_db() as db, db.cursor() as sql:
        sql.execute(
            "SELECT s.state, count(a.id) FROM observations_stagedinput s LEFT JOIN observations_importattempt a ON a.stage_id=s.id WHERE s.id=%s GROUP BY s.id",
            [staged.pk],
        )
        state, created = sql.fetchone()
    assert (state, created, attempted_publication) == ("ready", 0, [])
    witness(
        record_property,
        pg_at=clock(),
        mutation=mutation,
        winning_commit=committed.isoformat(),
        status=answer.status_code,
        created=created,
        stage_state=state,
    )
