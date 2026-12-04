"""V13 observation identity, statistical content and ticket invalidation via the API."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

import pytest
from observations.models import Batch, CityObservation, Receipt
from observations.revisions import correct_mapping
from s05_support import HOUR, START, candidate, city, ingest, product
from test_s05_private import (
    SCOPE,
    check,
    create_plan,
    csv_response,
    login,
    prepare_csv,
    read_version,
)
from test_s05_selection import DETAIL, parent, post

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("first_version", (1, None), ids=("same-version", "unordered"))
def test_conflicting_sample_changes_qualification_saved_content_and_old_ticket(
    django_user_model, first_version
):
    op = django_user_model.objects.create_superuser("v13-curator")
    web = login(
        django_user_model.objects.create_user("v13-conflict", password="v13-conflict-test-abcdef")
    )
    p = product("v13-qual", "C")
    a = city(p)
    original = candidate(p, value=10, token=first_version)
    ingest(op, p, [original])
    query = parent(p, [a], method="statistics", hours=1)
    saved = create_plan(web, query)
    before, group = read_version(web, query)
    ticket = check(prepare_csv(web, group), 201)
    key = CityObservation.objects.get(product=p)
    current = key.revisions.get(is_current=True).pk
    assert before["columns"][0]["V"] == 1
    ingest(op, p, [candidate(p, value=20, token=1)])
    ingest(op, p, [original])
    again, changed_group = read_version(web, query)
    assert again["input_version"] != before["input_version"]
    col = again["columns"][0]
    assert (col["E"], col["O"], col["V"], col["exclusions"]["disputed"]) == (1, 1, 0, 1)
    row = check(post(web, DETAIL, changed_group), 200)["results"][0]
    assert (row["quality"], row["revision"], row["value"]) == ("disputed", current, None)
    assert key.revisions.filter(candidate=True, is_current=False).count() == 1
    assert check(csv_response(web, ticket), 409) == {"code": "input_changed"}
    assert (
        check(post(web, "/api/v1/me/saved-queries/" + saved["id"] + "/run/" + SCOPE, {}), 200)[
            "state"
        ]
        == "data_changed"
    )


def test_mapping_correction_inherits_source_boundary_and_invalidates_ticket(django_user_model):
    op = django_user_model.objects.create_superuser("v13-map-curator")
    web = login(
        django_user_model.objects.create_user("v13-corrected", password="v13-corrected-test-abcdef")
    )
    p = product("v13-map", "C")
    a = city(p)
    corrected = candidate(p, value="10000", unit="µg/m³", token=4, rule=2, rule_version="f.co.v2")
    first = replace(corrected, data=replace(corrected.data, value=Decimal(40)), rule=1)
    ingest(op, p, [first, candidate(p, at=START + HOUR, value=10, token=1)])
    query = parent(p, [a], method="statistics", hours=2)
    saved = create_plan(web, query)
    initial, group = read_version(web, query)
    ticket = check(prepare_csv(web, group), 201)
    key = CityObservation.objects.get(product=p, observed_at_utc=START)
    original = key.revisions.get(is_current=True)
    source = Receipt.objects.get(city_revision=original)
    assert (
        correct_mapping(
            op.pk,
            p.pk,
            "city",
            key.pk,
            original.pk,
            key.watermark,
            corrected,
            "F original unit correction",
        )
        == "local_mapping_fix"
    )
    corrected = key.revisions.get(is_current=True)
    derived = Receipt.objects.get(city_revision=corrected)
    assert (derived.outcome, derived.collection_metadata) == (
        "local_mapping_fix",
        {"derived_from_receipt": source.pk},
    )
    assert derived.batch.source_reference_id == source.batch.source_reference_id
    ingest(op, p, [candidate(p, at=START + HOUR, value=40, token=4)])
    latest, changed_group = read_version(web, query)
    assert latest["input_version"] != initial["input_version"]
    assert Decimal(latest["whole_period_mean"]) == Decimal(initial["whole_period_mean"]) == 25
    column = latest["columns"][0]
    assert (column["E"], column["O"], column["V"]) == (2, 2, 2)
    first_row, second_row = check(post(web, DETAIL, changed_group), 200)["results"]
    assert first_row["revision"] == corrected.pk and Decimal(first_row["value"]) == 10
    assert datetime.fromisoformat(first_row["fetched_at"]) == source.batch.fetched_at
    assert first_row["attribution"] == source.batch.source_reference.credit
    assert Decimal(second_row["value"]) == 40
    history = {
        "product": p.pk,
        "scope": "synthetic",
        "cities": a.pk,
        "mode": "window",
        "indicators": "CO",
        "report_kind": "hourly",
        "window_definition": "hourly_label_unspecified",
        "start": START.isoformat(),
        "end": (START + 2 * HOUR).isoformat(),
    }
    latest_row, mapped_row = check(web.get("/api/v1/observations/query/", history), 200)["results"]
    assert latest_row["revision"] == second_row["revision"]
    assert mapped_row["revision"] == corrected.pk and Decimal(mapped_row["value"]) == 10
    assert datetime.fromisoformat(mapped_row["fetched_at"]) == source.batch.fetched_at
    assert (
        check(post(web, "/api/v1/me/saved-queries/" + saved["id"] + "/run/" + SCOPE, {}), 200)[
            "state"
        ]
        == "data_changed"
    )
    assert check(csv_response(web, ticket), 409) == {"code": "input_changed"}

    Batch.objects.filter(pk=source.batch_id).update(redacted=True)
    after, after_group = read_version(web, query)
    assert after["input_version"] != latest["input_version"]
    assert (after["columns"][0]["O"], after["columns"][0]["V"]) == (1, 1)
    (remaining,) = check(post(web, DETAIL, after_group), 200)["results"]
    assert remaining["revision"] == second_row["revision"]
    (remaining,) = check(web.get("/api/v1/observations/query/", history), 200)["results"]
    assert remaining["revision"] == second_row["revision"]
