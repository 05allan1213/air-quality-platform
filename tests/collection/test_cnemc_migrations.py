"""Forward, backwards and pending S03 delivery in a test-owned PostgreSQL database."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_0014_retains_populated_hourly_run_items_and_receipts():
    from collection.registration import install
    from django.contrib.auth import get_user_model
    from observations.national_source import publication_material

    user = get_user_model().objects.create_superuser(username="F-0014-operator")
    material = publication_material()["cnemc.fixture"][0]
    code = "city-list-hour"
    ids = install(
        user.pk,
        dict(
            namespace="cnemc.fixture",
            collection_limits=dict(
                max_concurrent=1, min_interval_seconds=45, max_requests=6, period_seconds=3600
            ),
            products=[
                dict(
                    code=code,
                    evidence="F",
                    attribution="F",
                    source_reference={k: material[k] for k in ("dataset", "version")},
                )
            ],
            jobs=[dict(product=code, executor=user.pk, selection={"mode": "all"})],
        ),
    )
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old_target = [("collection", "0013_freeze_historical_allocations")]
    try:
        executor.migrate(old_target)
        old = executor.loader.project_state(
            [t for t in leaves if t[0] != "collection"] + old_target
        ).apps

        def table(name):
            return old.get_model(name).objects

        job = table("collection.Job").get(pk=ids["jobs"][0])
        p = job.product
        at = datetime(2026, 12, 4, 10, tzinfo=UTC)
        city = table("observations.City").create(
            source_id=p.source_id, geography="999901", name="F migration city"
        )
        batch = table("observations.Batch").create(
            product=p, profile=job.profile, source_reference_id=p.source_reference_id
        )
        window = table("collection.WorkWindow").create(
            product=p,
            scope_key="national",
            profile=job.profile,
            selection=job.selection,
            target_start=at,
            target_end=at + timedelta(hours=1),
        )
        run = table("collection.Run").create(
            job=job,
            window=window,
            executor_id=user.pk,
            actor_id=user.pk,
            reason="manual",
            endpoint="A01",
            status="finished",
            request_state="responded",
            reserved_at=at,
            fetched_at=at,
            batch=batch,
            source_reference_id=p.source_reference_id,
        )
        cell = dict(
            run=run,
            window=window,
            object_code=city.geography,
            indicator="AQI",
            generation=1,
            owner=uuid4(),
            observed_at=at,
            accepted=True,
            status="accepted",
            item_key=f"{city.pk}/{at.isoformat()}/AQI",
        )
        item = table("collection.RunItem").create(**cell)
        key = table("observations.CityObservation").create(
            product=p,
            city=city,
            object_code=city.geography,
            indicator="AQI",
            observed_at_utc=at,
            report_kind="hourly",
            window_definition="hourly_label_unspecified",
            standard_series="unknown",
            source_local_date=at.date(),
        )
        rev = table("observations.CityRevision").create(
            key=key,
            revision_no=1,
            is_current=True,
            value=42,
            unit="1",
            quality="valid",
            kind="initial",
            actor_id=user.pk,
        )
        receipt = table("observations.Receipt").create(
            batch=batch,
            city_revision=rev,
            collection_item=item,
            ordinal=1,
            rule_version=1,
            outcome="first",
        )

        def snapshot():
            return [
                table(name).values().get(pk=pk)
                for name, pk in [
                    ("collection.Job", job.pk),
                    ("collection.WorkWindow", window.pk),
                    ("collection.Run", run.pk),
                    ("observations.Batch", batch.pk),
                    ("collection.RunItem", item.pk),
                    ("observations.CityObservation", key.pk),
                    ("observations.CityRevision", rev.pk),
                    ("observations.Receipt", receipt.pk),
                ]
            ]

        before = snapshot()
        assert "local_report_date" not in before[4]
        MigrationExecutor(connection).migrate(leaves)
        assert snapshot() == before
        from collection.models import RunItem

        current = RunItem.objects.get(pk=item.pk)
        assert (
            current.local_report_date is current.report_city_id is None
            and current.observed_at == at
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            RunItem.objects.create(
                run_id=run.pk,
                window_id=window.pk,
                item_key="wrong-date",
                object_code=city.geography,
                indicator="AQI",
                generation=1,
                owner=uuid4(),
                local_report_date=at.date(),
                report_city_id=city.pk,
            )
        assert list(current.receipts.values_list("batch_id", "city_revision_id")) == [
            (batch.pk, rev.pk)
        ]
        assert MigrationExecutor(connection).migration_plan(leaves) == []
    finally:
        MigrationExecutor(connection).migrate(leaves)


@pytest.mark.django_db(transaction=True)
def test_0015_round_trip_retains_a02_hourly_and_h_inventory(django_user_model):
    from collection.admission import cell_key
    from collection.registration import install
    from observations import import_uci
    from observations.models import Receipt as CurrentReceipt
    from observations.national_source import publication_material
    from observations.uci_catalog import register_uci
    from observations.uci_source import uci_receipt_lineage

    previous = ("collection", "0014_daily_runitem")
    rolling = ("collection", "0015_rolling_city_reports")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    other_leaves = [target for target in leaves if target[0] != "collection"]
    try:
        apps = executor.migrate([*other_leaves, previous]).apps
        user = django_user_model.objects.create_superuser(username="F-0015-operator")
        codes = ("city-list-day", "city-list-hour")
        materials = (
            {"dataset": "Loopback A02 fixture", "version": "s09-daily-aqi-f-v1"},
            {
                field: publication_material()["cnemc.fixture"][0][field]
                for field in ("dataset", "version")
            },
        )
        object_code = "999915"
        ids = install(
            user.pk,
            dict(
                namespace="cnemc.fixture",
                collection_limits=dict(
                    max_concurrent=1, min_interval_seconds=45, max_requests=6, period_seconds=3600
                ),
                products=[
                    dict(code=code, evidence="F", attribution="F", source_reference=ref)
                    for code, ref in zip(codes, materials, strict=True)
                ],
                cities=[
                    dict(
                        product=codes[0],
                        code=object_code,
                        name="F migration city",
                        geography=object_code,
                        evidence="F directory",
                        **{"from": "2026-01-01T00:00:00Z"},
                    )
                ],
                jobs=[
                    dict(product=code, executor=user.pk, selection={"mode": "all"})
                    for code in codes
                ],
            ),
        )
        h = register_uci(user.pk)
        identities = []

        def table(name):
            return apps.get_model(name).objects

        def keep(row):
            identities.append((row._meta.label, row.pk))
            return row

        def create(name, **fields):
            return keep(table(name).create(**fields))

        def revision(model, key, value, unit):
            return create(
                f"observations.{model}Revision",
                key=key,
                revision_no=1,
                is_current=True,
                value=value,
                unit=unit,
                quality="valid",
                kind="initial",
                actor_id=user.pk,
            )

        def receipt(batch, **lineage):
            return create(
                "observations.Receipt",
                batch=batch,
                ordinal=1,
                rule_version=1,
                outcome="first",
                **lineage,
            )

        tz = ZoneInfo("Asia/Shanghai")
        day_start = datetime(2026, 12, 4, tzinfo=tz)
        hour_start = day_start + timedelta(hours=9)
        city_id = keep(
            table("observations.CityIdentifier").get(
                source_id=ids["source"],
                kind="code",
                code=object_code,
                active_period__contains=day_start,
            )
        ).city_id
        city = keep(table("observations.City").get(pk=city_id))
        receipts = []
        for endpoint, job_id, start, duration in zip(
            ("A02", "A01"),
            ids["jobs"],
            (day_start, hour_start),
            (timedelta(days=1), timedelta(hours=1)),
            strict=True,
        ):
            job = keep(table("collection.Job").get(pk=job_id))
            product = keep(job.product)
            keep(product.source_reference)
            daily = endpoint == "A02"
            at = None if daily else start.astimezone(UTC)
            day = start.date() if daily else None
            batch = create(
                "observations.Batch",
                product=product,
                profile=job.profile,
                source_reference=product.source_reference,
                fetched_at=start + duration,
            )
            window = create(
                "collection.WorkWindow",
                product=product,
                scope_key="national",
                profile=job.profile,
                selection=job.selection,
                target_start=start,
                target_end=start + duration,
                generation=1,
                closed_at=batch.fetched_at,
                result="complete",
            )
            run = create(
                "collection.Run",
                job=job,
                window=window,
                executor_id=user.pk,
                actor_id=user.pk,
                reason="manual",
                endpoint=endpoint,
                status="finished",
                request_state="responded",
                manifest_count=1,
                reserved_at=batch.fetched_at,
                fetched_at=batch.fetched_at,
                finished_at=batch.fetched_at,
                batch=batch,
                generation=1,
                source_reference=product.source_reference,
            )
            item = create(
                "collection.RunItem",
                run=run,
                window=window,
                object_code=object_code,
                indicator="AQI",
                generation=1,
                owner=uuid4(),
                accepted=True,
                status="accepted",
                item_key=cell_key(city.pk, day or at, "AQI"),
                observed_at=at,
                local_report_date=day,
                report_city=city if daily else None,
            )
            key = create(
                "observations.CityObservation",
                product=product,
                city=city,
                object_code=object_code,
                indicator="AQI",
                source_local_date=start.date(),
                observed_at_utc=at,
                local_report_date=day,
                report_kind="daily" if daily else "hourly",
                window_definition="local_daily" if daily else "hourly_label_unspecified",
                standard_series="unknown",
            )
            receipts.append(
                receipt(
                    batch,
                    collection_item=item,
                    city_revision=revision("City", key, 0 if daily else 42, "1"),
                )
            )

        # An authored sample with the registered H archive identities, without reading the archive.
        keep(h)
        keep(h.source_reference)
        epoch = keep(
            table("observations.SiteEpoch").get(station__source_id=h.source_id, name="Changping")
        )
        keep(epoch.station)
        keep(epoch.city)
        keep(table("observations.StationIdentifier").get(station=epoch.station, code=epoch.name))
        keep(table("observations.CityIdentifier").get(city=epoch.city, code="Beijing"))
        h_start = import_uci.START.replace(tzinfo=tz)
        key = create(
            "observations.StationObservation",
            product_id=h.pk,
            site_epoch=epoch,
            object_code=epoch.name,
            indicator="PM2.5",
            observed_at_utc=h_start,
            source_local_date=h_start.date(),
            report_kind="hourly",
            window_definition=import_uci.NORMALIZATION.window_definition,
            standard_series="not_applicable",
        )
        batch = create(
            "observations.Batch",
            product_id=h.pk,
            profile=import_uci.PROFILE,
            identity=import_uci.SHA256,
            source_reference_id=h.source_reference_id,
        )
        h_receipt = receipt(batch, station_revision=revision("Station", key, 12, "µg/m³"))
        receipts.append(h_receipt)

        def snapshot():
            assert list(
                CurrentReceipt.objects.filter(uci_receipt_lineage(h)).values_list("pk", flat=True)
            ) == [h_receipt.pk]
            assert list(
                table("observations.Receipt")
                .filter(batch_id__in=[r.batch_id for r in receipts], outcome="first")
                .order_by("pk")
                .values_list("pk", flat=True)
            ) == [r.pk for r in receipts]
            return {(name, pk): table(name).values().get(pk=pk) for name, pk in identities}

        before = snapshot()
        for target in (rolling, previous, rolling):
            executor = MigrationExecutor(connection)
            backwards = target == previous
            assert [
                (step.app_label, step.name, reverse)
                for step, reverse in executor.migration_plan([target])
            ] == [(*rolling, backwards)]
            executor.migrate([target])
            assert not MigrationExecutor(connection).migration_plan([target])
            assert snapshot() == before
    finally:
        MigrationExecutor(connection).migrate(leaves)


@pytest.mark.django_db(transaction=True)
def test_pending_s03_run_and_grants_survive_upgrade_and_disposable_rollback():
    old = [
        ("collection", "0006_reconcile_legacy_quota"),
        ("observations", "0009_receipt_collection_metadata"),
    ]
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps

        def model(name):
            return apps.get_model(name)

        actor = model("auth.User").objects.create(username="F-upgrade")
        source = model("observations.Source").objects.create(namespace="s03.fixture", publisher="F")
        product = model("observations.Product").objects.create(
            source=source,
            code="L",
            family="F",
            shape="L",
            level="city",
            synthetic=True,
            contract_version="s03.f.v1",
        )
        grant = model("observations.UseGrant").objects.create(
            product=product,
            operation="acquire_online",
            audience="platform",
            geography="*",
            data_from=date.min,
            data_until=date.max,
            fields=["*"],
            terms="F legacy",
            terms_version="1",
            confirmed_by=actor,
        )
        job = model("collection.Job").objects.create(
            product=product, executor=actor, profile="f-exact-v1", expected_codes=None
        )
        now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        window = model("collection.WorkWindow").objects.create(
            product=product,
            scope_key="national",
            target_start=now,
            target_end=now + timedelta(hours=1),
            profile=job.profile,
        )
        uid = uuid4()
        run = model("collection.Run").objects.create(
            job=job,
            window=window,
            actor=actor,
            executor=actor,
            reason="manual",
            request_id=uid,
            dispatch_due=now,
        )
        MigrationExecutor(connection).migrate(leaves)
        from collection.models import Run

        recovered = Run.objects.select_related("job", "window").get(pk=run.pk)
        assert (
            recovered.status,
            recovered.request_id,
            recovered.endpoint,
            recovered.validation_grant_id,
            recovered.reserved_at,
        ) == ("pending", uid, "", None, None)
        assert (
            recovered.window.selection == recovered.job.selection == {}
            and not recovered.job.disposed
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT max_total_requests, endpoints, terms_version FROM observations_usegrant WHERE id=%s",
                [grant.pk],
            )
            assert cursor.fetchone() == (None, "[]", "1")
        MigrationExecutor(connection).migrate(old)
        assert model("collection.Run").objects.get(pk=run.pk).request_id == uid
        grant.delete()  # Dispose the test-owned V3 row before freezing the archive again.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_get_functiondef('s03_freeze_job'::regproc)")
            assert "NEW.disposed" not in cursor.fetchone()[0]
    finally:
        MigrationExecutor(connection).migrate(leaves)
