import json
from io import StringIO
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from observations.catalog import resolve
from observations.models import (
    CatalogChange,
    CityIdentifier,
    CityObservation,
    DirectoryEvidence,
    StationIdentifier,
    StationObservation,
)
from observations.policy import Denied
from s05_support import END, HOUR, START, candidate, city, ingest, product, site

pytestmark = pytest.mark.django_db(transaction=True)

DOCUMENT = {
    "publisher": "Project-authored F catalogue authority",
    "citation": "F directory change notice 1, appendix A",
    "statement": "2024-01-01T04:00Z effective. F code 101 becomes 901 for the same city.",
}
AT = START + 4 * HOUR


@pytest.fixture
def operator(django_user_model):
    user = django_user_model.objects.create_user(username="catalogue-operator")
    user.user_permissions.set(
        Permission.objects.filter(codename__in=["manage_catalog", "review_observation"])
    )
    return user


def run(operator, *args):
    out = StringIO()
    call_command("catalog_evidence", "--actor", operator.username, *args, stdout=out)
    return json.loads(out.getvalue())


def submit(operator, tmp_path, spec):
    path = tmp_path / "material.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return run(operator, "--record", str(path))


def proposal(action, p, identifier, **fields):
    return {
        "action": action,
        "request_id": str(uuid4()),
        "product": p.pk,
        "identifier": identifier.pk,
        "code": identifier.code,
        "at": AT.isoformat(),
        "evidence": DOCUMENT,
    } | fields


def test_city_code_period_record_and_read(operator, tmp_path, django_user_model):
    importer = django_user_model.objects.create_superuser(username="catalogue-fixture-importer")
    p = product("local-catalogue-city", "C")
    parent = city(p, "101")
    old = CityIdentifier.objects.get(city=parent)
    ingest(importer, p, [candidate(p, "101", at=START + HOUR)])
    spec = proposal("city_code_change", p, old, new_code="901")
    applied = submit(operator, tmp_path, spec)
    assert applied["status"] == "applied", applied
    assert applied["source"] == p.source.namespace and applied["specification"] == spec
    assert run(operator, "--show", applied["action_id"]) == applied
    assert submit(operator, tmp_path, spec) == applied
    with pytest.raises(CommandError, match="request_conflict"):
        submit(operator, tmp_path, spec | {"new_code": "902"})
    result = applied["result"]
    old.refresh_from_db()
    new = CityIdentifier.objects.get(pk=result["new_identifier"])
    assert old.active_period.upper == new.active_period.lower == AT
    assert (old.active_period.lower, new.active_period.upper) == (START, END)
    assert new.city_id == old.city_id == parent.pk
    assert new.evidence == f"catalogue evidence {applied['action_id']}"
    assert resolve(p, "101", START + HOUR)[0] == parent
    assert resolve(p, "901", AT)[0] == parent
    with pytest.raises(Denied, match="identity_unresolved"):
        resolve(p, "101", AT)
    assert CityObservation.objects.get(product=p).city_id == parent.pk
    assert CityObservation.objects.get(product=p).object_code == "101"
    other = django_user_model.objects.create_user(username="other-catalogue-operator")
    other.user_permissions.set(operator.user_permissions.all())
    with pytest.raises(CommandError, match="not_found"):
        run(other, "--show", applied["action_id"])
    operator.user_permissions.remove(Permission.objects.get(codename="manage_catalog"))
    with pytest.raises(CommandError, match="permission_denied"):
        run(operator, "--show", applied["action_id"])
    with pytest.raises(CommandError, match="permission_denied"):
        submit(operator, tmp_path, spec)


def test_city_conflicts_are_durable_without_reassigning_observations(
    operator, tmp_path, django_user_model
):
    importer = django_user_model.objects.create_superuser(username="catalogue-fixture-importer")
    p = product("local-catalogue-conflicts", "C")
    parent = city(p, "101")
    city(p, "902")
    old = CityIdentifier.objects.get(city=parent)
    ingest(importer, p, [candidate(p, "101", at=AT + HOUR, window="hourly_right_label")])
    args = ["city_code_change", p, old]
    for spec, expected in (
        (proposal(*args, new_code="901", evidence=None), "directory_evidence_unavailable"),
        (proposal(*args, new_code="902"), "catalog_conflict"),
        (proposal(*args, new_code="901"), "observation_boundary_conflict"),
    ):
        pending = submit(operator, tmp_path, spec)
        assert pending["status"] == "mapping_review_required", pending
        assert pending["result"] == {"reason": expected}
        assert run(operator, "--show", pending["action_id"]) == pending
    old.refresh_from_db()
    assert old.active_period.upper == END
    assert resolve(p, "101", AT)[0] == parent
    assert CityIdentifier.objects.count() == 2 and DirectoryEvidence.objects.count() == 3
    assert CityObservation.objects.get(product=p).city_id == parent.pk


def test_station_site_change_and_code_reuse_keep_historical_observation(
    operator, tmp_path, django_user_model
):
    importer = django_user_model.objects.create_superuser(username="catalogue-fixture-importer")
    p = product("local-catalogue-station")
    previous = site(p, "101")
    old = StationIdentifier.objects.get(station=previous.station)
    destination = city(p, "201")
    next_site = site(p, "301", parent=destination, start=AT + HOUR)
    ingest(importer, p, [candidate(p, "101", at=AT, window="hourly_right_label")])
    spec = proposal(
        "relocate",
        p,
        old,
        epoch=previous.pk,
        target=destination.pk,
        target_city_code="201",
        evidence=DOCUMENT | {"statement": "At 04:00Z F station 101 moved into F city 201."},
    )
    for patch, reason in (
        ({"evidence": None}, "directory_evidence_unavailable"),
        ({"target_city_code": "301"}, "precondition_conflict"),
        ({"at": (AT - HOUR / 2).isoformat()}, "observation_boundary_conflict"),
    ):
        blocked = submit(operator, tmp_path, spec | patch | {"request_id": str(uuid4())})
        assert blocked["status"] == "mapping_review_required", blocked
        assert blocked["result"] == {"reason": reason}
        assert run(operator, "--show", blocked["action_id"]) == blocked
        assert resolve(p, "101", AT)[0] == previous
    applied = submit(operator, tmp_path, spec)
    assert applied["status"] == "applied", applied
    assert run(operator, "--show", applied["action_id"]) == applied
    previous.refresh_from_db()
    moved = resolve(p, "101", AT)[0]
    assert previous.active_period.upper == moved.active_period.lower == AT
    assert moved.station_id == previous.station_id and moved.city_id == destination.pk
    assert moved.location_evidence == f"catalogue evidence {applied['action_id']}"
    assert {
        move.epoch_id for move in CatalogChange.objects.filter(action_id=applied["action_id"])
    } == {
        previous.pk,
        moved.pk,
    }
    reuse = proposal(
        "reuse_code",
        p,
        old,
        epoch=moved.pk,
        target=next_site.pk,
        at=(AT + HOUR).isoformat(),
        evidence=DOCUMENT
        | {"statement": "At 05:00Z the publisher assigned F code 101 to F site 301."},
    )
    reused = submit(operator, tmp_path, reuse)
    assert reused["status"] == "applied", reused
    assert run(operator, "--show", reused["action_id"]) == reused
    old.refresh_from_db()
    new = StationIdentifier.objects.get(pk=reused["result"]["new_identifier"])
    assert old.active_period.upper == new.active_period.lower == AT + HOUR
    assert resolve(p, "101", AT + HOUR)[0] == next_site
    assert resolve(p, "101", AT, AT - HOUR, AT)[0] == previous
    assert StationObservation.objects.get(product=p).site_epoch_id == previous.pk
