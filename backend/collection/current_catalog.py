"""Current identities evidenced by an hourly CNEMC publication, under the source lock."""

import re
from collections import defaultdict

from django.db.models import Q
from observations.models import City, CityIdentifier
from observations.national_places import current_place
from psycopg.types.range import Range


def register_current_cities(run, rows):
    """Never infer earlier validity, an expected roster, or a location from first sight."""
    source = run.job.product.source
    maps_current_publication = run.endpoint == "A01"
    names = defaultdict(set)
    name_codes = defaultdict(set)
    since = {}
    area_since = {}
    issues = {}
    for row in rows:
        code = row.city_code
        if not code or not re.fullmatch(r"[0-9]{6}", code) or code == "000000":
            issues[code] = "invalid_city_code"
            continue
        names[code].add(row.area)
        name_codes[row.area].add(code)
        start = row.time.window_start or row.time.observed_at_utc
        since[code] = min(since.get(code, start), start)
        area_since[row.area] = min(area_since.get(row.area, start), start)

    existing = defaultdict(list)
    known_names = defaultdict(set)
    directory_scope = Q(code__in=names)
    if run.endpoint == "A07":
        directory_scope |= Q(city__name__in=area_since)
    for ident in CityIdentifier.objects.filter(
        directory_scope, source=source, city__source=source, kind="code"
    ).select_related("city"):
        if ident.code in names:
            existing[ident.code].append(ident)
        if (
            run.endpoint == "A07"
            and (at := area_since.get(ident.city.name)) is not None
            and at in ident.active_period
        ):
            known_names[ident.city.name].add(ident.code)
    if run.endpoint == "A07":
        # A known city corroborates only its own code/name, not other rows with the same label.
        for code, candidates in existing.items():
            for identity in candidates:
                if since[code] in identity.active_period and identity.city.name in names[code]:
                    names[code] = {identity.city.name}
                    break
    cities, identities = [], []
    # An hourly publication establishes a new hourly period using its own code/name.
    # Reuse the City where a prior report already recorded the same pair.
    day_cities = defaultdict(set)
    unmatched = names.keys() - existing.keys()
    if unmatched:
        from .models import RunItem

        reports = RunItem.objects.filter(
            run__endpoint="A02",
            window__product__source=source,
            report_city__source=source,
            object_code__in=unmatched,
            local_report_date__isnull=False,
        )
        for code, city_id, name in reports.values_list(
            "object_code", "report_city_id", "report_city__name"
        ).distinct():
            day_cities[(code, name)].add(city_id)
    for code, labels in names.items():
        label = next(iter(labels))
        match_codes = known_names.get(label) or name_codes[label]
        if len(labels) != 1 or match_codes != {code}:
            issues[code] = "city_identity_conflict"
            continue
        if existing[code]:
            # Missing historical or future epochs require independent evidence.
            identity = next(
                (
                    ident
                    for ident in existing[code]
                    if since[code] in ident.active_period and ident.city.name == label
                ),
                None,
            )
            if identity is None:
                issues[code] = "city_identity_conflict"
            else:
                changes = []
                if identity.source_reference_id is None:
                    identity.source_reference_id = run.source_reference_id
                    changes.append("source_reference")
                if (
                    maps_current_publication
                    and not identity.map_place_id
                    and (point := current_place(code, label, since[code]))
                ):
                    identity.map_place_id = point["place_id"]
                    identity.map_valid_from = since[code]
                    changes.extend(["map_place_id", "map_valid_from"])
                if changes:
                    identity.save(update_fields=changes)
            continue
        known_ids = day_cities[(code, label)]
        if len(known_ids) > 1:
            issues[code] = "city_identity_conflict"
            continue
        if known_ids:
            city = City(pk=next(iter(known_ids)))
        else:
            city = City(source=source, name=label, geography=code)
            cities.append(city)
        point = current_place(code, label, since[code]) if maps_current_publication else None
        identities.append((city, code, point))
    City.objects.bulk_create(cities)
    CityIdentifier.objects.bulk_create(
        [
            CityIdentifier(
                source=source,
                city=city,
                source_reference_id=run.source_reference_id,
                code=code,
                active_period=Range(since[code], None, "[)"),
                map_place_id=point["place_id"] if point else "",
                map_valid_from=since[code] if point else None,
                evidence=f"{run.endpoint} CityCode/Area; run {run.pk}",
            )
            for city, code, point in identities
        ]
    )
    return issues
