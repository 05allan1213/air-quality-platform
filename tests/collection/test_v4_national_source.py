"""A job or an old batch cannot acquire broader terms by pointing to another dataset."""

from datetime import UTC, datetime, timedelta

import pytest
from collection.admission import admission
from collection.cnemc_jobs import PROFILE
from collection.models import Job, Run, WorkWindow
from collection.registration import install
from django.core.management import call_command
from legacy_receipts import grant_count
from observations.models import Product, Source, SourceReference
from observations.national_places import current_place, verified_place
from observations.national_source import (
    SAMPLE_TIMES,
    check_sample_attempt,
    check_sample_window,
    publication_material,
    publication_runs,
    publication_sources,
)
from observations.policy import Denied

LIMITS = dict(min_interval_seconds=0, max_concurrent=1, period_seconds=60, max_requests=4)


@pytest.mark.django_db
def test_local_thesis_edition_keeps_historical_sample_separate(settings, django_user_model):
    settings.CNEMC_MODE = "off"
    owner = django_user_model.objects.create_superuser("thesis-source-check")
    call_command("init_public_catalog")
    product = Product.objects.get(code="city-list-hour")
    sample = next(
        row for row in publication_material()["cnemc"] if row["version"] == "local-sample-20261204"
    )
    card = dict(
        code=product.code,
        attribution=product.attribution,
        evidence=product.evidence,
        source_reference={"dataset": sample["dataset"], "version": "local-thesis-facts-v1"},
    )
    target = datetime(2026, 12, 5, 0, tzinfo=UTC)
    manifest = dict(
        namespace="cnemc",
        collection_limits=LIMITS,
        products=[card],
        jobs=[
            dict(
                product=product.code,
                executor=owner.pk,
                selection={"mode": "all"},
                cadence=3600,
                first_due=(target + timedelta(minutes=30)).isoformat(),
            )
        ],
    )
    registered = install(owner.pk, manifest)
    old = SourceReference.objects.create(source=product.source, **sample)
    assert install(owner.pk, manifest) == registered
    job = Job.objects.get(pk=registered["jobs"][0])
    assert not job.enabled and not Run.objects.exists()
    assert not publication_sources(product.source).filter(pk=old.pk).exists()
    with pytest.raises(Denied, match="unregistered_profile"):
        admission(job, owner.pk, target, target + timedelta(hours=1), allow_paused=True)
    settings.CNEMC_MODE = "periodic"
    assert admission(job, owner.pk, target, target + timedelta(hours=1), allow_paused=True) == (
        LIMITS,
        None,
    )
    assert grant_count() == 0


@pytest.mark.django_db
def test_a01_material_bound_to_connector_and_receipt(settings, django_user_model):
    owner = django_user_model.objects.create_superuser("a01-source-check")
    settings.CNEMC_FIXTURE_HTTP = True
    settings.CNEMC_MODE = "periodic"
    code = "city-list-hour"
    reference = {k: publication_material()["cnemc.fixture"][0][k] for k in ("dataset", "version")}
    card = dict(code=code, evidence="F", attribution="F", source_reference=reference)
    manifest = dict(
        namespace="cnemc.fixture",
        collection_limits=LIMITS,
        products=[card],
        jobs=[dict(product=code, executor=owner.pk, selection={"mode": "all"})],
    )
    with pytest.raises(Denied, match="select_dataset_reference"):
        install(owner.pk, manifest | {"products": [dict(code=code, grants=[])]})
    with pytest.raises(Denied, match="source_scope_unverified"):
        install(owner.pk, manifest | {"namespace": "cnemc"})
    ids = install(owner.pk, manifest)
    job = Job.objects.get(pk=ids["jobs"][0])
    product = job.product
    restricted = SourceReference.objects.create(
        source=product.source,
        **(
            publication_material()["cnemc.fixture"][0]
            | dict(
                version="original-exact",
                scope="One past exact reading",
                restrictions="Historical batch only",
            )
        ),
    )
    product.source_reference = restricted
    product.save(update_fields=["source_reference"])
    at = datetime(2026, 12, 4, 6, tzinfo=UTC)
    with pytest.raises(Denied, match="source_scope_unverified"):
        admission(job, owner.pk, at, at, allow_paused=True, endpoint="A01")
    assert not publication_sources(product.source).filter(pk=restricted.pk).exists()
    assert not Run.objects.exists() and grant_count() == 0


def test_point_basis_has_an_observation_time_for_direct_and_crosswalk_matches():
    before = datetime(2026, 12, 3, 23, tzinfo=UTC)
    after = datetime(2026, 12, 4, 6, tzinfo=UTC)
    for code, name, place_id in [
        ("110000", "北京市", "1159151595"),
        ("659004", "五家渠市", "gn:1529085"),
    ]:
        assert current_place(code, name, before) is None
        assert verified_place(code, name, place_id, at=before) is None
        assert verified_place(code, name, place_id, at=after)["place_id"] == place_id


@pytest.mark.django_db
def test_registration_can_configure_only_an_uninitialized_national_catalog(
    settings, django_user_model, monkeypatch
):
    from observations import national_source

    owner = django_user_model.objects.create_superuser("a01-cold-catalog")
    settings.CNEMC_MODE = "off"
    call_command("init_public_catalog")
    product = Product.objects.get(code="city-list-hour", source__namespace="cnemc")
    source = product.source
    material = publication_material()["cnemc"][0]
    reference = {k: material[k] for k in ("dataset", "version")}
    card = dict(
        code=product.code,
        evidence=product.evidence,
        attribution=product.attribution,
        source_reference=reference,
    )
    manifest = dict(namespace=source.namespace, collection_limits=LIMITS, products=[card])
    with pytest.raises(Denied, match="outside_source_sample"):
        install(owner.pk, manifest)
    with pytest.raises(Denied, match="source_scope_unverified"):
        install(
            owner.pk,
            manifest
            | {"products": [card | {"source_reference": reference | {"version": "unverified"}}]},
        )
    source.refresh_from_db()
    assert source.collection_limits is None and not SourceReference.objects.exists()

    # This case isolates registration from the separately tested supervised runtime gate.
    calls = []
    monkeypatch.setattr(national_source, "check_sample_access", lambda: calls.append(True))
    Source.objects.filter(pk=source.pk).update(collection_pause="operator_pause")
    with pytest.raises(Denied, match="registration_conflict"):
        install(owner.pk, manifest)
    assert not calls
    Source.objects.filter(pk=source.pk).update(collection_pause="")
    legacy = Job.objects.create(
        product=product, executor=owner, profile=PROFILE, selection={"mode": "all"}
    )
    with pytest.raises(Denied, match="registration_conflict"):
        install(owner.pk, manifest)
    assert not calls
    legacy.delete()
    ids = install(owner.pk, manifest)
    assert ids == {"source": source.pk, "products": {product.code: product.pk}, "jobs": []}
    source.refresh_from_db()
    product.refresh_from_db()
    assert (
        source.collection_limits == LIMITS
        and product.source_reference.version == reference["version"]
    )
    assert calls == [True] and not Run.objects.exists()
    with pytest.raises(Denied, match="registration_conflict"):
        install(owner.pk, manifest | {"collection_limits": LIMITS | {"max_requests": 5}})


@pytest.mark.django_db
def test_real_study_fails_closed_outside_supervised_instance(settings, django_user_model):
    owner = django_user_model.objects.create_superuser("a01-offline-boundary")
    settings.CNEMC_MODE = "periodic"
    material = publication_material()["cnemc"][0]
    first, second = SAMPLE_TIMES
    hour = timedelta(hours=1)
    code = "city-list-hour"
    manifest = dict(
        namespace="cnemc",
        collection_limits=LIMITS,
        products=[
            dict(
                code=code,
                evidence="Named releases",
                attribution=material["credit"],
                source_reference={k: material[k] for k in ("dataset", "version")},
            )
        ],
    )
    with pytest.raises(Denied, match="outside_source_sample"):
        install(owner.pk, manifest)
    assert not SourceReference.objects.exists() and not Product.objects.exists()

    # A restored or pre-existing database with the exact material is not a supervised sample.
    source = Source.objects.create(namespace="cnemc", collection_limits=LIMITS)
    ref = SourceReference.objects.create(source=source, **material)
    p = Product.objects.create(
        source=source,
        source_reference=ref,
        code=code,
        family="L",
        shape="L",
        level="city",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    job = Job.objects.create(product=p, executor=owner, profile=PROFILE, selection={"mode": "all"})
    for at in (first - hour, first, second, second + hour):
        with pytest.raises(Denied, match="source_scope_unverified"):
            admission(job, owner.pk, at, at + hour, allow_paused=True, endpoint="A01")
        if at not in SAMPLE_TIMES:
            with pytest.raises(Denied, match="outside_source_sample"):
                check_sample_window(ref, at, at + hour)
        else:
            check_sample_window(ref, at, at + hour)
    window = WorkWindow.objects.create(
        product=p,
        scope_key="national",
        target_start=first,
        target_end=first + hour,
        profile=job.profile,
        selection=job.selection,
        standard=job.standard,
    )
    base = dict(
        job=job,
        window=window,
        actor=owner,
        executor=owner,
        endpoint="A01",
        source_reference=p.source_reference,
    )
    manual = Run.objects.create(**base, reason="manual")
    scheduled = Run.objects.create(
        **base, reason="scheduled", scheduled_for=first + timedelta(minutes=44)
    )
    with pytest.raises(Denied, match="outside_source_sample"):
        check_sample_attempt(manual)
    check_sample_attempt(scheduled)
    assert not publication_sources(source).exists() and not publication_runs(p).exists()
    scheduled.reserved_at = scheduled.scheduled_for
    scheduled.request_state = "possible"
    scheduled.save(update_fields=["reserved_at", "request_state"])
    with pytest.raises(Denied, match="outside_source_sample"):
        check_sample_attempt(scheduled)
    assert grant_count() == 0
