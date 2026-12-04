"""Current station identities from the CNEMC station publication."""

from collections import defaultdict

from django.db.models import Q
from observations.catalog import boundary_conflicts, covers, identity_instant
from observations.cnemc_sources import directory_sources
from observations.models import CityIdentifier, SiteEpoch, Station, StationIdentifier
from psycopg.types.range import Range


def _at_row(item, row):
    stamp = row.time
    return identity_instant(stamp.observed_at_utc, stamp.window_end) in item.active_period and (
        stamp.window_start is None
        or covers(item.active_period, stamp.window_start, stamp.window_end)
    )


def _city_at(run, row, by_code, selected, city_conflicts):
    by_city_name = run.endpoint == "A04" and row.city_code is None
    candidates = selected if by_city_name else by_code.get(row.city_code, ())
    matches = [ident for ident in candidates if _at_row(ident, row)]
    if row.city_code in city_conflicts:
        return None, city_conflicts[row.city_code]
    if len(matches) != 1:
        return None, "identity_unresolved"
    identity = matches[0]
    if identity.code in city_conflicts:
        return None, city_conflicts[identity.code]
    if identity.city.name != row.area or (
        run.endpoint == "A04" and identity.city_id != run.job.city_id
    ):
        return None, "city_mismatch"
    return identity.city, None


def _matches_station(row, identifiers, epochs, city_id, name, editions):
    for ident in identifiers:
        if (
            ident.source_reference_id in editions
            and _at_row(ident, row)
            and any(
                epoch.source_reference_id in editions
                and epoch.city_id == city_id
                and epoch.name == name
                and _at_row(epoch, row)
                for epoch in epochs[ident.station_id]
            )
        ):
            return True
    return False


def close_unsupported_identity(identifiers, epochs, city_id, name, since):
    # Separate an unproven open legacy identity from the first observed current one.
    # A name match does not establish historical continuity or physical co-location.
    if any(ident.active_period.lower >= since for ident in identifiers):
        return False
    overlapping = [
        ident
        for ident in identifiers
        if ident.active_period.upper is None or ident.active_period.upper > since
    ]
    if len(overlapping) != 1:
        return False
    ident = overlapping[0]
    if ident.source_reference_id is not None or ident.active_period.upper is not None:
        return False
    active_epochs = [epoch for epoch in epochs[ident.station_id] if since in epoch.active_period]
    if len(active_epochs) != 1:
        return False
    epoch = active_epochs[0]
    if (
        epoch.source_reference_id is not None
        or epoch.active_period.lower >= since
        or epoch.active_period.upper is not None
        or epoch.city_id != city_id
        or epoch.name != name
        or StationIdentifier.objects.filter(
            station=ident.station, kind="code", active_period__overlap=Range(since, None, "[)")
        )
        .exclude(pk=ident.pk)
        .exists()
        or next(boundary_conflicts(epoch, since), None) is not None
    ):
        return False
    ident.active_period = Range(ident.active_period.lower, since, "[)")
    epoch.active_period = Range(epoch.active_period.lower, since, "[)")
    ident.save(update_fields=["active_period"])
    epoch.save(update_fields=["active_period"])
    return True


def uses_current_station_catalog(run):
    product = run.job.product
    return (
        run.source_reference_id is not None
        and product.shape == "S"
        and product.source.namespace == ("cnemc.fixture" if product.synthetic else "cnemc")
        and {"A04": "station-city-hour", "A07": "station-national-hour"}.get(run.endpoint)
        == product.code
    )


def register_current_stations(run, rows, city_conflicts):
    """Return issues by station code. Caller holds the Source lock for the transaction."""
    if not uses_current_station_catalog(run) or run.reason == "backfill":
        return {}
    source_id = run.job.product.source_id
    grouped = defaultdict(list)
    city_codes = set()
    for row in rows:
        grouped[row.object_code].append(row)
        if row.city_code is not None:
            city_codes.add(row.city_code)
    if not grouped:
        return {}

    city_query = Q(code__in=city_codes)
    if run.endpoint == "A04" and run.job.city_id is not None:
        city_query |= Q(city_id=run.job.city_id)
    by_code, selected = defaultdict(list), []
    for ident in CityIdentifier.objects.filter(
        city_query, source_id=source_id, kind="code", city__source_id=source_id
    ).select_related("city"):
        by_code[ident.code].append(ident)
        if ident.city_id == run.job.city_id:
            selected.append(ident)

    identifiers = defaultdict(list)
    station_ids = set()
    for ident in StationIdentifier.objects.filter(
        source_id=source_id, kind="code", code__in=grouped
    ).select_related("station"):
        identifiers[ident.code].append(ident)
        if ident.station.source_id == source_id:
            station_ids.add(ident.station_id)
    epochs = defaultdict(list)
    for epoch in SiteEpoch.objects.filter(station_id__in=station_ids, city__source_id=source_id):
        epochs[epoch.station_id].append(epoch)

    editions = set(directory_sources(run.job.product, station=True).values_list("pk", flat=True))
    issues = {}
    new = []
    for station_code, station_rows in grouped.items():
        cities = {}
        names = {row.station_name for row in station_rows}
        if len(names) != 1 or None in names or "" in names:
            issues[station_code] = "station_identity_conflict"
            continue
        for row in station_rows:
            city, issue = _city_at(run, row, by_code, selected, city_conflicts)
            if issue:
                issues[station_code] = issue
                break
            cities[city.pk] = city
        if station_code in issues:
            continue
        if len(cities) != 1:
            issues[station_code] = "station_identity_conflict"
            continue
        city = next(iter(cities.values()))
        name = next(iter(names))
        existing = identifiers.get(station_code, ())
        if existing and all(
            _matches_station(row, existing, epochs, city.pk, name, editions) for row in station_rows
        ):
            continue
        since = min(row.time.window_start or row.time.observed_at_utc for row in station_rows)
        if existing and not close_unsupported_identity(existing, epochs, city.pk, name, since):
            issues[station_code] = "station_identity_conflict"
            continue
        new.append((station_code, Station(source_id=source_id, name=name), city, since))

    fields = "Area/Job.city" if run.endpoint == "A04" else "CityCode/Area"
    evidence = f"{run.endpoint} StationCode/PositionName + {fields}, run {run.pk}"
    Station.objects.bulk_create([station for _, station, _, _ in new])
    StationIdentifier.objects.bulk_create(
        [
            StationIdentifier(
                source_id=source_id,
                source_reference_id=run.source_reference_id,
                station=station,
                code=code,
                active_period=Range(since, None, "[)"),
                evidence=evidence,
            )
            for code, station, _, since in new
        ]
    )
    SiteEpoch.objects.bulk_create(
        [
            SiteEpoch(
                station=station,
                city=city,
                source_reference_id=run.source_reference_id,
                name=station.name,
                active_period=Range(since, None, "[)"),
                location_evidence=evidence,
                certainty="documented",
            )
            for _, station, city, since in new
        ]
    )
    return issues
