"""Concurrent national and research reads on disposable PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event

import pytest
from collection.admission import lock_job
from collection.cnemc_jobs import DAY_PROFILE
from collection.models import Job
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import OperationalError, connection, connections, transaction
from django.test import Client
from observations import s04_national, s08_series_selection
from observations.models import Product, Source
from observations.normalization import STANDARD_2012
from s05_support import START, candidate, city, ingest, product
from test_s04_national import URL as NATIONAL
from test_s04_national import http_client, put, sample
from test_s08_series import URL as SERIES
from test_s08_series import query

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def data(django_user_model):
    operator = django_user_model.objects.create_superuser("lock-test-operator")
    reader = django_user_model.objects.create_user("lock-test-reader")
    listing = product("lock-list", "L")
    concentration = product("lock-city", "C", source=listing.source)
    city(listing)
    put(operator, listing, "authored national observation", sample(listing, "001", 21, at=START))
    ingest(operator, concentration, [candidate(concentration, at=START)])
    client = http_client(reader)
    peers = {
        "national": (
            NATIONAL,
            dict(home="1", standard_series=STANDARD_2012, scope="synthetic", product=listing.pk),
        ),
        "series": (SERIES, query(product=concentration.pk, projection="products")),
    }
    return client, peers, concentration


def get(client, peer):
    own = Client()
    own.cookies = deepcopy(client.cookies)
    try:
        return own.get(*peer)
    finally:
        connections.close_all()


def pause_active_read(monkeypatch, kind):
    arrived, release = Event(), Event()
    module, symbol = (
        (s04_national, "_read_national")
        if kind == "national"
        else (s08_series_selection, "_sql_page")
    )
    actual = getattr(module, symbol)

    def perform(*args, **kwargs):
        result = actual(*args, **kwargs)
        arrived.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(module, symbol, perform)
    return arrived, release


@pytest.mark.parametrize("first", ["national", "series"])
def test_same_session_can_read_national_and_series_at_the_same_time(data, monkeypatch, first):
    client, peers, _ = data
    second = "series" if first == "national" else "national"
    arrived, release = pause_active_read(monkeypatch, first)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(get, client, peers[first])
        try:
            assert arrived.wait(5)
            concurrent = pool.submit(get, client, peers[second]).result(timeout=3)
            assert concurrent.status_code == 200, concurrent.json()
            assert concurrent.json()["results"]
        finally:
            release.set()
        complete = pending.result(timeout=5)
        assert complete.status_code == 200, complete.json()
        assert complete.json()["results"]


def test_national_does_not_block_same_source_daily_job(data, django_user_model, monkeypatch):
    client, peers, concentration = data
    daily = product("lock-daily", "D", source=concentration.source)
    executor = django_user_model.objects.get(username="lock-test-operator")
    job = Job.objects.create(product=daily, executor=executor, profile=DAY_PROFILE)
    arrived, release = pause_active_read(monkeypatch, "national")
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(get, client, peers["national"])
        try:
            assert arrived.wait(5)
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '500ms'")
                locked = lock_job(job.pk)
                assert (locked.pk, locked.product_id, locked.product.source_id) == (
                    job.pk,
                    daily.pk,
                    concentration.source_id,
                )
        finally:
            release.set()
        response = pending.result(timeout=5)
        assert response.status_code == 200 and response.json()["results"]


@pytest.mark.parametrize("kind", ["national", "series"])
def test_readers_protect_exact_dependencies_from_writes(data, django_user_model, monkeypatch, kind):
    client, peers, concentration = data
    arrived, release = pause_active_read(monkeypatch, kind)
    changes = [(Product, concentration.pk, "SET evidence = 'waiting'")]
    if kind == "series":
        changes.extend(
            [
                (Source, concentration.source_id, "SET publisher = 'waiting'"),
                (
                    django_user_model,
                    django_user_model.objects.get(username="lock-test-reader").pk,
                    "SET last_name = 'waiting'",
                ),
                (
                    Session,
                    client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "SET expire_date = clock_timestamp()",
                ),
            ]
        )
    else:
        changes.append((Product, peers["national"][1]["product"], "SET evidence = 'waiting'"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(get, client, peers[kind])
        try:
            assert arrived.wait(5)
            for model, pk, update in changes:
                table = connection.ops.quote_name(model._meta.db_table)
                key = connection.ops.quote_name(model._meta.pk.column)
                for sql in (f"UPDATE {table} {update}", f"DELETE FROM {table}"):
                    with pytest.raises(OperationalError) as failure, transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute("SET LOCAL lock_timeout = '150ms'")
                            cursor.execute(f"{sql} WHERE {key} = %s", [pk])
                    assert failure.value.__cause__.sqlstate == "55P03"
        finally:
            release.set()
        assert pending.result(timeout=5).status_code == 200


@pytest.mark.parametrize("kind", ["national", "series"])
def test_read_does_not_return_data_after_its_session_expires(data, monkeypatch, kind):
    client, peers, _ = data
    key = client.cookies[settings.SESSION_COOKIE_NAME].value
    table = connection.ops.quote_name(Session._meta.db_table)
    arrived, release = pause_active_read(monkeypatch, kind)
    with connection.cursor() as cursor:
        cursor.execute(
            f"UPDATE {table} SET expire_date = clock_timestamp() + interval '3 seconds' "
            "WHERE session_key = %s RETURNING expire_date",
            [key],
        )
        expiry = cursor.fetchone()[0]
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(get, client, peers[kind])
        try:
            assert arrived.wait(3), "request must pass initial authentication before expiration"
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM %s - clock_timestamp())))",
                    [expiry],
                )
        finally:
            release.set()
        response = pending.result(timeout=5)
        assert response.status_code == 403
        assert response.json() == {"code": "not_authenticated"}
