"""Project-authored observations for the isolated S08 national profile."""

import secrets
from datetime import UTC, datetime, timedelta

SNAPSHOT = datetime(2024, 2, 2, tzinfo=UTC)
HOUR = timedelta(hours=1)
EVIDENCE = "S08 authored synthetic fixture v1"


def seed_f(run):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.core.management import call_command
    from observations.normalization import LEVELS, STANDARD_2012, STANDARD_2026
    from s05_support import candidate, city, ingest, product

    call_command("migrate", interactive=False, verbosity=0)
    users = get_user_model().objects
    curator = users.create_user(f"{run}-curator")
    curator.user_permissions.add(
        Permission.objects.get(content_type__app_label="observations", codename="import_history")
    )
    accounts = {}
    for role, permissions in (
        ("reader", ()),
        ("peer", ()),
        ("operator", ("observations.manage_collection", "observations.run_collection")),
        ("reviewer", ("observations.review_observation",)),
        ("diagnostics", ("accounts.diagnose_operations",)),
    ):
        password = secrets.token_urlsafe(32)
        user = users.create_user(f"{run}-{role}", password=password)
        for name in permissions:
            app, codename = name.split(".")
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=codename)
            )
        accounts[role] = {"id": user.pk, "username": user.username, "password": password}

    fixture = product(f"s08-national-{run}", "L")
    cities, rows = [], []

    def row(code, indicator, value, standard=None):
        return candidate(
            fixture,
            code,
            SNAPSHOT,
            value,
            indicator=indicator,
            fetched_at=SNAPSHOT + HOUR,
            **(
                {
                    "standard_series": standard,
                    "standard_basis": "source_stated",
                    "standard_evidence": EVIDENCE,
                }
                if standard
                else {}
            ),
        )

    definitions = (
        ("101", "North Sample", "north", 31),
        ("202", "Central Sample", "central", 67),
        ("303", "South Sample", "south", 112),
        *(
            (f"{400 + i}", f"Fixture City {i:02}", ("north", "central", "south")[i % 3], 36 + 3 * i)
            for i in range(1, 49)
        ),
        ("499", "Expected Only Sample", "south", None),
    )
    for code, name, geography, aqi in definitions:
        entity = city(
            fixture,
            code,
            name=name,
            geography=geography,
            start=SNAPSHOT - 4 * timedelta(days=1),
            end=SNAPSHOT + 2 * timedelta(days=1),
        )
        if aqi is not None:
            cities.append({"id": entity.pk, "name": name, "code": code})
            rows.append(row(code, "AQI", aqi, STANDARD_2012))
            rows.extend(row(code, indicator, 2) for indicator in LEVELS)
    rows.extend([row("101", "AQI", 44, STANDARD_2026), row("202", "AQI", 80)])
    ingest(curator, fixture, rows)
    curator.is_active = False
    curator.save(update_fields=["is_active"])
    return {
        "origin": "F",
        "snapshot_at": SNAPSHOT.isoformat(),
        "products": {"L": fixture.pk},
        "cities": cities,
        "accounts": accounts,
    }
