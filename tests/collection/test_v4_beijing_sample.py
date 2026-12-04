"""The dated C/S edition supplies its own target, independently of the 11/22 batch."""

from datetime import timedelta

import pytest
from collection.admission import admission, check_sample_trigger
from collection.models import Job, Run
from collection.registration import install
from django.contrib.auth.models import Permission
from django.core.management import call_command
from observations import national_source
from observations.cnemc_sources import (
    BEIJING_CODE,
    BEIJING_IDENTIFIED_AT,
    BEIJING_TIMES,
    BEIJING_VERSION,
)
from observations.models import CityIdentifier, Product, SourceReference
from observations.policy import Denied

HOUR = timedelta(hours=1)


def study(owner):
    endpoints = {"city-live-hour": "city", "station-city-hour": "station"}
    return {
        "namespace": "cnemc",
        "collection_limits": {
            "min_interval_seconds": 60,
            "max_requests": 4,
            "period_seconds": 7200,
            "max_concurrent": 1,
        },
        "products": [
            dict(
                code=code,
                evidence="CNEMC About/Index",
                attribution="CNEMC",
                source_reference=dict(
                    dataset=f"CNEMC Beijing {entity} hourly observations", version=BEIJING_VERSION
                ),
            )
            for code, entity in endpoints.items()
        ],
        "jobs": [
            dict(
                product=code,
                city_code=BEIJING_CODE,
                executor=owner.pk,
                selection={"mode": "all"},
                first_due=(BEIJING_TIMES[0] + timedelta(minutes=44)).isoformat(),
            )
            for code in endpoints
        ],
    }


@pytest.mark.django_db
def test_beijing_references_cannot_register_in_ordinary_or_restored_databases(
    django_user_model, settings
):
    settings.CNEMC_MODE = "periodic"
    user = django_user_model.objects.create_superuser("local-test")
    manifest = study(user)
    for product in manifest["products"]:
        with pytest.raises(Denied, match="outside_source_sample"):
            install(user.pk, manifest | {"products": [product], "jobs": []})
    assert not SourceReference.objects.exists() and not Product.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("public_catalog", [False, True])
def test_sample_jobs_use_verified_current_city_and_only_two_source_hours(
    django_user_model, settings, monkeypatch, public_catalog
):
    settings.CNEMC_MODE = "periodic"
    operator = django_user_model.objects.create_user("study-operator")
    operator.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="observations",
            codename__in=("manage_collection", "run_collection"),
        )
    )
    # Exercise selection separately from the real PG lease and teardown in the runtime check.
    monkeypatch.setattr(national_source, "supervised_sample_rows", lambda rows, _deadline: rows)
    monkeypatch.setattr(national_source, "check_sample_access", lambda _deadline: None)
    if public_catalog:
        call_command("init_public_catalog")
    manifest = study(operator)
    ids = install(operator.pk, manifest)
    if public_catalog:
        national = Product.objects.get(code="city-list-hour")
        assert (
            national.source_reference_id is None
            and not Job.objects.filter(product=national).exists()
        )
    assert install(operator.pk, manifest) == ids
    identity = CityIdentifier.objects.get()
    assert identity.code == BEIJING_CODE and identity.active_period.lower == BEIJING_IDENTIFIED_AT
    for endpoint, job_id in zip(("A03", "A04"), ids["jobs"], strict=True):
        job = Job.objects.select_related("product__source_reference", "city").get(pk=job_id)
        assert job.city.name == "北京市" and job.city_id == identity.city_id
        for hour in BEIJING_TIMES:
            admission(job, operator.pk, hour, hour + HOUR, allow_paused=True, endpoint=endpoint)
        for hour in (BEIJING_TIMES[0] - HOUR, BEIJING_TIMES[-1] + HOUR):
            with pytest.raises(Denied, match="outside_source_sample"):
                admission(job, operator.pk, hour, hour + HOUR, allow_paused=True, endpoint=endpoint)
        for reason in ("manual", "review", "retry", "backfill"):
            with pytest.raises(Denied, match="outside_source_sample"):
                check_sample_trigger(
                    endpoint, job.product.source_reference, reason, BEIJING_TIMES[0]
                )
    for code in ("310000", "000000"):
        with pytest.raises(Denied, match="identity_unresolved"):
            install(operator.pk, manifest | {"jobs": [manifest["jobs"][0] | {"city_code": code}]})
    assert Run.objects.count() == 0 and CityIdentifier.objects.count() == 1


@pytest.mark.django_db
def test_beijing_study_preserves_preexisting_unsupported_directory(
    django_user_model, settings, monkeypatch
):
    from observations.models import City, Source
    from psycopg.types.range import Range

    settings.CNEMC_MODE = "periodic"
    operator = django_user_model.objects.create_superuser("local-boundary-test")
    manifest = study(operator)
    source = Source.objects.create(
        namespace="cnemc", publisher="CNEMC", collection_limits=manifest["collection_limits"]
    )
    city = City.objects.create(source=source, name="北京市", geography=BEIJING_CODE)
    original = CityIdentifier.objects.create(
        source=source,
        city=city,
        code=BEIJING_CODE,
        active_period=Range(BEIJING_IDENTIFIED_AT - HOUR, None),
    )
    monkeypatch.setattr(national_source, "check_sample_access", lambda _deadline: None)
    monkeypatch.setattr(national_source, "supervised_sample_rows", lambda rows, _deadline: rows)
    with pytest.raises(Denied, match="identity_unresolved"):
        install(operator.pk, manifest)
    original.refresh_from_db()
    assert (
        original.source_reference_id is None
        and not Run.objects.exists()
        and not Product.objects.exists()
    )
