"""Idempotent, offline CNEMC registration from an operator's bounded private manifest."""

import re
from datetime import datetime

from django.db import transaction
from observations.cnemc_sources import (
    BEIJING_CODE,
    BEIJING_DEADLINE,
    BEIJING_IDENTIFIED_AT,
    BEIJING_NAME,
    beijing_sample,
    source_material,
)
from observations.dataset_reads import national_catalog
from observations.models import (
    Batch,
    City,
    CityIdentifier,
    Product,
    SiteEpoch,
    Source,
    SourceReference,
    Station,
    StationIdentifier,
)
from observations.policy import Denied, actor, clock
from psycopg.types.range import Range

from . import cnemc_jobs
from .adapters import cnemc
from .admission import validate_limits
from .models import Job, Run
from .services import register_job


def schema(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() <= {*required, *optional}:
        raise Denied("invalid_manifest")


def text(value, maximum=100):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= maximum
        or value.strip() != value
        or not value.isprintable()
    ):
        raise Denied("invalid_manifest")
    return value


def sequence(values, cap):
    if not isinstance(values, list) or len(values) > cap:
        raise Denied("invalid_manifest")
    return values


def moment(value):
    try:
        at = datetime.fromisoformat(text(value, 48))
        if at.utcoffset() is None:
            raise ValueError
        return at
    except ValueError:
        raise Denied("invalid_manifest") from None


def dataset_reference(product, value):
    from observations.national_source import check_sample_access, local_sample, publication_material

    schema(value, {"dataset", "version"})
    value = {k: text(v) for k, v in value.items()}
    source = product.source
    endpoint = cnemc.PRODUCTS[product.code]
    materials = (
        publication_material().get(source.namespace, ())
        if endpoint == "A01"
        else source_material(product, endpoint)
    )
    for material in materials:
        if (material["dataset"], material["version"]) == (value["dataset"], value["version"]):
            selected = SourceReference(**value)
            if endpoint == "A01" and local_sample(selected):
                check_sample_access()
            elif beijing_sample(selected):
                check_sample_access(BEIJING_DEADLINE)
            ref, _ = SourceReference.objects.get_or_create(
                source=source, **value, defaults=material
            )
            if any(getattr(ref, field) != item for field, item in material.items()):
                raise Denied("source_material_mismatch")
            return ref
    raise Denied("source_scope_unverified")


def job_city(product, code, at):
    identities = CityIdentifier.objects.filter(source=product.source, kind="code", code=code)
    identity = identities.filter(active_period__contains=at).first()
    if identity is not None:
        if beijing_sample(product.source_reference):
            from observations.dataset_reads import directory_rows

            if (
                code != BEIJING_CODE
                or identity.city.name != BEIJING_NAME
                or identity.city.geography != code
                or not directory_rows(product, identities.filter(pk=identity.pk)).exists()
            ):
                raise Denied("identity_unresolved")
        return identity.city_id
    # The official single-city endpoint needs a city before its first request. The
    # checked A03 code/Area and independent A04 Area are recorded in the source study.
    if (
        not beijing_sample(product.source_reference)
        or code != BEIJING_CODE
        or at < BEIJING_IDENTIFIED_AT
        or identities.exists()
    ):
        raise Denied("identity_unresolved")
    city = City.objects.create(source=product.source, name=BEIJING_NAME, geography=code)
    CityIdentifier.objects.create(
        city=city,
        source=product.source,
        code=code,
        active_period=Range(BEIJING_IDENTIFIED_AT, None, "[)"),
        source_reference=product.source_reference,
        evidence="A03 CityCode/Area and A04 Area, checked 2026-12-04 06:15 UTC",
    )
    return city.pk


def catalog_period(row):
    lo = moment(row["from"])
    hi = moment(row["until"]) if row.get("until") else None
    if hi and hi <= lo:
        raise Denied("invalid_catalog")
    return Range(lo, hi, "[)")


def identifier(source, code, period, model):
    matches = list(
        model.objects.filter(source=source, kind="code", code=code, active_period__overlap=period)[
            :2
        ]
    )
    if matches and (len(matches) != 1 or matches[0].active_period != period):
        raise Denied("catalog_period_conflict")
    return matches[0] if matches else None


def catalog(source, products, cities, stations):
    for rows, station in ((cities, False), (stations, True)):
        seen = set()
        for row in rows:
            schema(
                row,
                {
                    "product",
                    "code",
                    "name",
                    "from",
                    "evidence",
                    "city_code" if station else "geography",
                },
                {"until"} if station else {"until", "map_place_id"},
            )
            code, name = text(row["code"]), text(row["name"])
            evidence = text(row["evidence"], 240)
            period = catalog_period(row)
            if (code, period.lower) in seen:
                raise Denied("duplicate_catalog_entry")
            seen.add((code, period.lower))
            product = products.get(text(row["product"]))
            if product is None:
                raise Denied("invalid_manifest")
            # A city/station publication is not independent evidence for hand-entered history.
            if not product.synthetic and not (
                product.national_publication and product.current_publication
            ):
                raise Denied("catalog_requires_independent_evidence")
            if not station:
                geo = text(row["geography"])
                if not product.synthetic and not re.fullmatch(r"[0-9]{6}", code):
                    raise Denied("invalid_city_code")
                place_id = text(row["map_place_id"], 16) if "map_place_id" in row else ""
                if place_id:
                    from observations.national_places import verified_place

                    if (
                        not product.national_publication
                        or verified_place(code, name, place_id, at=period.lower) is None
                    ):
                        raise Denied("invalid_map_identity")
                ident = identifier(source, code, period, CityIdentifier)
                if ident:
                    if (ident.city.name, ident.city.geography, ident.evidence) != (
                        name,
                        geo,
                        evidence,
                    ):
                        raise Denied("catalog_conflict")
                    if place_id and ident.map_place_id != place_id:
                        if ident.map_place_id:
                            raise Denied("catalog_conflict")
                        ident.map_place_id = place_id
                        ident.map_valid_from = (
                            period.lower if product.national_publication else None
                        )
                        ident.save(update_fields=["map_place_id", "map_valid_from"])
                else:
                    city = City.objects.create(source=source, name=name, geography=geo)
                    CityIdentifier.objects.create(
                        source=source,
                        city=city,
                        code=code,
                        active_period=period,
                        evidence=evidence,
                        source_reference_id=product.source_reference_id,
                        map_place_id=place_id,
                        map_valid_from=period.lower
                        if product.national_publication and place_id
                        else None,
                    )
            else:
                city = (
                    CityIdentifier.objects.select_related("city")
                    .filter(
                        source=source,
                        kind="code",
                        code=text(row["city_code"]),
                        active_period__contains=period,
                    )
                    .first()
                )
                if not city or product.level != "station":
                    raise Denied("identity_unresolved")
                ident = identifier(source, code, period, StationIdentifier)
                if ident:
                    if (
                        ident.evidence != evidence
                        or not SiteEpoch.objects.filter(
                            station_id=ident.station_id,
                            city=city.city,
                            name=name,
                            active_period=period,
                            location_evidence=evidence,
                        ).exists()
                    ):
                        raise Denied("catalog_conflict")
                else:
                    st = Station.objects.create(source=source, name=name)
                    StationIdentifier.objects.create(
                        source=source,
                        station=st,
                        source_reference_id=product.source_reference_id,
                        code=code,
                        active_period=period,
                        evidence=evidence,
                    )
                    SiteEpoch.objects.create(
                        station=st,
                        city=city.city,
                        source_reference_id=product.source_reference_id,
                        name=name,
                        active_period=period,
                        location_evidence=evidence,
                        certainty="documented",
                    )


@transaction.atomic
def install(actor_id, manifest):
    actor(actor_id, "manage_collection")
    schema(
        manifest,
        {"namespace", "collection_limits", "products"},
        {"cities", "stations", "jobs", "validation_allocation"},
    )
    if "validation_allocation" in manifest:
        raise Denied("obsolete_validation_allocation")
    namespace = manifest["namespace"]
    if namespace not in ("cnemc", "cnemc.fixture"):
        raise Denied("invalid_manifest")
    limits = validate_limits(manifest["collection_limits"])
    synthetic = namespace == "cnemc.fixture"
    source, _ = Source.objects.get_or_create(
        namespace=namespace,
        defaults={
            "publisher": "Synthetic CNEMC fixture" if synthetic else "CNEMC",
            "collection_limits": limits,
        },
    )
    source = Source.objects.select_for_update().get(pk=source.pk)
    initialize_limits = source.collection_limits is None
    if initialize_limits:
        existing = Product.objects.select_for_update().filter(source=source)
        placeholder = existing.filter(code="city-list-hour").first()
        if (
            namespace != "cnemc"
            or source.publisher != "CNEMC"
            or source.collection_pause
            or source.collection_resume_after
            or placeholder is None
            or not national_catalog(placeholder)
            or placeholder.source_reference_id is not None
            or placeholder.collection_pause
            or existing.exclude(pk=placeholder.pk).exists()
            or SourceReference.objects.filter(source=source).exists()
            or Job.objects.filter(product__source=source).exists()
            or Run.objects.filter(window__product__source=source).exists()
            or Batch.objects.filter(product__source=source).exists()
        ):
            raise Denied("registration_conflict")
    elif source.collection_limits != limits:
        raise Denied("registration_conflict")
    products, jobs = {}, []
    for item in sequence(manifest["products"], len(cnemc.PRODUCTS)):
        if isinstance(item, dict) and "grants" in item:
            raise Denied("select_dataset_reference")
        schema(item, {"code", "evidence", "attribution", "source_reference"})
        code = text(item["code"])
        if code not in cnemc.PRODUCTS or code in products:
            raise Denied("invalid_manifest")
        contract = cnemc.ENDPOINTS[cnemc.PRODUCTS[code]]
        config = dict(
            family="F" if synthetic else contract.shape,
            shape=contract.shape,
            level="station" if contract.shape == "S" else "city",
            synthetic=synthetic,
            source_timezone=cnemc.TIMEZONE,
            contract_version=cnemc.DAILY_VERSION if contract.shape == "D" else cnemc.VERSION,
            evidence=text(item["evidence"], 240),
            attribution=text(item["attribution"], 240),
        )
        p, _ = Product.objects.get_or_create(source=source, code=code, defaults=config)
        if any(getattr(p, k) != v for k, v in config.items()):
            raise Denied("registration_conflict")
        products[code] = p
        ref = dataset_reference(p, item["source_reference"])
        if p.source_reference_id != ref.pk:
            p.source_reference = ref
            p.save(update_fields=["source_reference"])
    if initialize_limits:
        # The default L identity is also present on installations that only collect C/S.
        if not products:
            raise Denied("registration_conflict")
        source.collection_limits = limits
        source.save(update_fields=["collection_limits"])
    catalog(
        source,
        products,
        sequence(manifest.get("cities", []), 2048),
        sequence(manifest.get("stations", []), 2048),
    )
    for spec in sequence(manifest.get("jobs", []), 2048):
        schema(
            spec,
            {"product", "executor", "selection"},
            {
                "city_code",
                "cadence",
                "first_due",
                "expected",
                "roster_basis",
                "standard",
                "backfill_policy",
                "validation_terms_version",
            },
        )
        p = products.get(text(spec["product"]))
        if p is None:
            raise Denied("invalid_manifest")
        context = cnemc_jobs.due_time(spec["first_due"]) if spec.get("first_due") else clock()
        city_id = None
        if spec.get("city_code"):
            city_id = job_city(p, text(spec["city_code"]), context)
        if "validation_terms_version" in spec:
            raise Denied("obsolete_validation_allocation")
        # Register through the same admission service; repeated manifests reuse the disabled configuration.
        new = register_job(
            actor_id,
            spec["executor"],
            p.pk,
            city_id,
            cnemc_jobs.profile_for(p),
            spec.get("cadence", 86400 if p.shape == "D" else 3600),
            spec.get("first_due"),
            spec.get("expected"),
            spec.get("roster_basis", ""),
            selection=spec["selection"],
            standard=spec.get("standard"),
            backfill_policy=spec.get("backfill_policy"),
            reuse=True,
        )
        jobs.append(new.pk)
    return {
        "source": source.pk,
        "products": {code: p.pk for code, p in products.items()},
        "jobs": jobs,
    }
