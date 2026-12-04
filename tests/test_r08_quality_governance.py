"""Formal HTTP governance with isolated project-authored verification input."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from accounts.models import GovernanceAction
from observations import shenzhen_daily
from observations.models import (
    CandidateClearance,
    CatalogChange,
    CityObservation,
    Product,
    QualityDecision,
    QualityIssue,
    SiteEpoch,
    StationIdentifier,
)
from observations.policy import clock
from s05_support import HOUR, START, candidate, city, ingest, product, site
from s06_witness import witness
from test_s05_selection import parent
from test_s06_accounts import permission, sign_in
from test_s06_accounts import sql_hook as sql_hook
from test_s06_accounts import web_clients as web_clients
from test_s06_quality import QUALITY, STATISTICS, action, ask, check, command

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "r08-governance disposable local fixture"


def formal_daily_dispute(actor):
    """Use normalized Shenzhen fixture captures with distinct fetch times."""
    captured = datetime(2026, 8, 1, tzinfo=UTC)
    day = date(2026, 7, 31)
    for i, value in enumerate((30, 40)):
        batch, created = shenzhen_daily.import_rows(
            actor.pk,
            captured + timedelta(hours=i),
            {day: {"aqi": value, "source_quality_text": "F status"}},
            reason="fixture-verification",
        )
        assert created
    event = QualityIssue.objects.get(product=batch.product, code="unordered_conflict")
    return event, day


def test_formal_review_retains_dispute_and_rejects_fixture_signatures(
    django_user_model, web_clients, record_property
):
    owner = django_user_model.objects.create_superuser("r08-author", password=PASSWORD)
    claimant, peer, observer = [
        django_user_model.objects.create_user(f"r08-{role}", password=PASSWORD)
        for role in ("claimant", "peer", "observer")
    ]
    for user in (claimant, peer, observer):
        user.user_permissions.add(permission("observations.review_observation"))
    for user in (claimant, peer):
        user.user_permissions.add(permission("accounts.adjudicate_quality"))
    claimant_web, peer_web, observer_web = [
        sign_in(web_clients(), user, PASSWORD) for user in (claimant, peer, observer)
    ]

    source = product("r08-formal-review-fixture", "C")
    first_city = city(source, "001")
    for value, token in ((10, 1), (20, 1), (30, 3)):
        ingest(owner, source, [candidate(source, value=value, token=token)])

    event = QualityIssue.objects.get(product=source, code="same_version_conflict")
    fixture_review = ask(claimant_web, event)
    assert set(fixture_review["evidence"]) == {"correct_source", "correct_mapping"}
    fixture_corrections = [command(fixture_review, verb) for verb in fixture_review["evidence"]]
    key = CityObservation.objects.get(product=source)
    versions = (key.watermark, key.qualification_version, key.revisions.count())
    assert key.disputed and versions == (3, 2, 3)
    statistics = check(
        observer_web.post(
            STATISTICS, json=parent(source, [first_city], hours=1, method="statistics")
        ),
        200,
    )
    assert (statistics["columns"][0]["O"], statistics["columns"][0]["V"]) == (1, 0)

    # Changing the label never promotes the unsigned fixture batch into formal evidence.
    Product.objects.filter(pk=source.pk).update(synthetic=False, family="C")
    assert check(claimant_web.get(f"{QUALITY}{event.pk}/"), 404) == {"code": "not_found"}
    event, day = formal_daily_dispute(owner)
    key = event.city_key
    versions = (key.watermark, key.qualification_version, key.revisions.count())
    formal = ask(claimant_web, event)
    assert formal["evidence"] == {}
    assert set(x["action"] for x in formal["allowed_actions"]) == {"claim", "hold", "close"}
    assert ask(observer_web, event)["allowed_actions"] == []
    for href in formal["evidence_links"].values():
        assert "scope=formal" in href
        check(claimant_web.get(href), 200)
    for correction in fixture_corrections:
        response = action(claimant_web, event, correction, 403)
        assert response == {"code": "mapping_evidence_mismatch"}
    assert GovernanceAction.objects.filter(target_kind="quality").count() == 0

    claim_command = command(formal, "claim")
    assert action(observer_web, event, claim_command, 403) == {"code": "permission_denied"}
    claimed = action(claimant_web, event, claim_command)
    assert claimed["status"] == "in_review"
    assert claimed["event_version"] == formal["event_version"] + 1
    assert action(claimant_web, event, claim_command)["action_id"] == claimed["action_id"]
    claim_review = ask(claimant_web, event)
    stale = command(formal, "close")
    assert action(claimant_web, event, stale, 409) == {"code": "precondition_conflict"}
    assert action(peer_web, event, command(claim_review, "close"), 409) == {
        "code": "precondition_conflict"
    }

    held = action(
        claimant_web,
        event,
        {
            "action": "hold",
            "reason_code": "retain_isolation",
            "expected_version": claim_review["event_version"],
            "request_id": str(uuid4()),
            "evidence_ref": None,
        },
    )
    assert held["status"] == "in_review"
    assert held["event_version"] == claimed["event_version"] + 1
    assert held["outcome"] == "hold"
    held_review = ask(claimant_web, event)
    assert held_review["disputed"] and held_review["candidate_revisions"]
    closed = action(claimant_web, event, command(held_review, "close"))
    assert closed["status"] == "resolved"
    assert closed["event_version"] == held["event_version"] + 1
    assert closed["outcome"] == "close"

    event.refresh_from_db()
    key.refresh_from_db()
    assert event.handler_id == claimant.pk and event.status == "resolved"
    assert event.resolved_at is not None
    assert key.disputed
    assert (key.watermark, key.qualification_version, key.revisions.count()) == versions
    assert key.revisions.get(is_current=True).value == 30
    assert key.revisions.filter(candidate=True).count() == 1
    assert GovernanceAction.objects.filter(target_kind="quality").count() == 3
    assert not CandidateClearance.objects.exists()
    assert not QualityDecision.objects.exists()

    current = check(
        observer_web.get(
            "/api/v1/observations/current/",
            params={
                "product": event.product_id,
                "city": key.city_id,
                "indicator": "AQI",
                "local_report_date": day.isoformat(),
                "report_kind": "daily",
                "window_definition": "local_daily",
                "standard_series": "unknown",
            },
        ),
        200,
    )
    assert current["count"] == 0 and current["reason"] == "unresolved_dispute"

    event.batch.redacted = True
    event.batch.save(update_fields=["redacted"])
    assert check(claimant_web.get(f"{QUALITY}{event.pk}/"), 404) == {"code": "not_found"}
    assert action(claimant_web, event, claim_command, 404) == {"code": "not_found"}
    witness(
        record_property,
        pg_at=clock(),
        condition="V4-normalized-Shenzhen-fixture-governance",
        correction_refs_refused=len(fixture_corrections),
        claimed_version=claimed["event_version"],
        held_version=held["event_version"],
        closed_version=closed["event_version"],
        still_disputed=key.disputed,
        analysis_eligible=statistics["columns"][0]["V"],
        signed_decisions=QualityDecision.objects.count(),
    )


def test_formal_directory_declines_fixture_relocation(django_user_model, web_clients):
    manager = django_user_model.objects.create_user("r08-catalog-manager", password=PASSWORD)
    manager.user_permissions.add(
        permission("observations.review_observation"), permission("accounts.manage_catalog")
    )
    web = sign_in(web_clients(), manager, PASSWORD)
    source = product("r08-formal-directory-fixture", "S")
    old = site(source, "001")
    new = city(source, "002", geography="F-destination")
    identifier = StationIdentifier.objects.get(station=old.station)
    path = f"/api/v1/admin/stations/{old.station_id}/changes/"
    request = {
        "product": source.pk,
        "action": "relocate",
        "identifier": identifier.pk,
        "at": (START + HOUR).isoformat(),
        "target": new.pk,
    }
    preview = check(web.get(path, params=request), 200)
    Product.objects.filter(pk=source.pk).update(synthetic=False, family="S")

    denied = {"code": "directory_evidence_unavailable"}
    assert check(web.get(path, params=request), 403) == denied
    assert (
        check(
            web.post(
                path,
                json={
                    "action": "relocate",
                    "reason_code": "documented_relocation",
                    "expected_version": preview["version"],
                    "request_id": str(uuid4()),
                    "evidence_ref": preview["evidence_ref"],
                },
            ),
            403,
        )
        == denied
    )
    assert list(SiteEpoch.objects.filter(station=old.station)) == [old]
    assert SiteEpoch.objects.get(pk=old.pk).active_period == old.active_period
    assert not CatalogChange.objects.exists()
    assert not GovernanceAction.objects.filter(target_kind="station").exists()
