"""Source preflight and cleanup without distributing real-source observation bytes."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone
from legacy_receipts import grant_count
from observations.controlled_storage import register_volume
from observations.history import check_import, expire_stages
from observations.models import Batch, ImportAttempt, QualityIssue, SiteEpoch, StagedInput
from observations.policy import Denied, Scope
from observations.uci_catalog import register_uci
from s02_support import BOUNDARY, START, candidate, create_product, create_site
from s02_support import ingest_fixture as ingest_batch

pytestmark = pytest.mark.django_db(transaction=True)


def test_uci_preflight_requires_a_verified_archive_reference_not_grants(django_user_model):
    curator = django_user_model.objects.create_user("curator")
    curator.user_permissions.add(
        Permission.objects.get(content_type__app_label="accounts", codename="manage_catalog")
    )
    user = django_user_model.objects.create_user("operator")
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label="observations", codename="import_history")
    )
    with pytest.raises(Denied, match="permission_denied"):
        register_uci(user.pk)
    product = register_uci(curator.pk)
    assert register_uci(curator.pk) == product
    assert (
        SiteEpoch.objects.filter(
            station__source_id=product.source_id,
            source_reference_id=product.source_reference_id,
            latitude__isnull=True,
            longitude__isnull=True,
        ).count()
        == 2
    )
    with pytest.raises(Denied, match="permission_denied"):
        check_import(product, curator.pk)
    assert grant_count() == 0
    check_import(product, user.pk)
    product.source_reference_id = None
    with pytest.raises(Denied, match="source_reference_required"):
        check_import(product, user.pk)


def test_pending_attempt_is_terminal_after_its_unconsumed_file_expires(
    django_user_model, settings, tmp_path
):
    user = django_user_model.objects.create_user("owner", is_superuser=True)
    product = create_product()
    settings.S02_STAGE_DIR = str(tmp_path)
    tmp_path.chmod(0o700)
    stage = StagedInput.objects.create(
        owner=user,
        product=product,
        expires_at=timezone.now() - timedelta(seconds=1),
        state="claimed",
        volume_generation=register_volume(tmp_path),
    )
    attempt = ImportAttempt.objects.create(
        product=product,
        stage=stage,
        actor=user,
        reason="historical_verification",
        dispatch="unconfirmed",
    )
    (tmp_path / str(stage.pk)).write_bytes(b"F")
    expire_stages()
    attempt.refresh_from_db()
    stage.refresh_from_db()
    assert (attempt.state, attempt.error_code, stage.state) == (
        "rejected",
        "invalid_stage",
        "cleared",
    )
    assert not (tmp_path / str(stage.pk)).exists()


def test_unbound_issue_keeps_mixed_batch_scope_and_attribution(django_user_model):
    user = django_user_model.objects.create_user("governor", is_superuser=True)
    product = create_product()
    create_site(product)
    batch, _ = ingest_batch(
        user.pk,
        product.pk,
        "F-mixed",
        "f-v1",
        [candidate(product, 1), candidate(product, 1, code="unknown")],
    )
    issue = QualityIssue.objects.get(batch=batch, code="identity_unresolved")
    assert Scope.from_issue(issue.scope) == Scope(
        "*", "unknown", "CO", START.date(), BOUNDARY.date()
    )
    from observations.quality_governance import checks

    assert checks(issue, product, None) == Scope.from_issue(issue.scope)
    assert batch.receipts.count() == 1 and batch.identity
    Batch.objects.filter(pk=batch.pk).update(redacted=True)
    issue.refresh_from_db()
    with pytest.raises(Denied, match="use_denied"):
        checks(issue, product, None)
    assert QualityIssue.objects.filter(pk=issue.pk).exists()


def test_registered_fixture_identity_cannot_embed_source_material(django_user_model):
    from observations.revisions import fixture_ticket
    from observations.revisions import ingest_batch as actual_ingest

    user = django_user_model.objects.create_user("maintainer", is_superuser=True)
    product = create_product()
    create_site(product)
    data = [candidate(product, 1)]
    profile = product.contract_version
    for identity in ("a" * 64, fixture_ticket(product.pk + 1)):
        with pytest.raises(Denied, match="invalid_batch"):
            actual_ingest(user.pk, product.pk, identity, profile, data)
    assert Batch.objects.filter(product=product).count() == 0
    ticket = fixture_ticket(product.pk)
    batch, created = actual_ingest(user.pk, product.pk, ticket, profile, data)
    assert created and actual_ingest(user.pk, product.pk, ticket, profile, data) == (batch, False)
    assert batch.identity not in ("a" * 64, ticket)


def test_current_read_resolves_an_active_registered_sibling_code(django_user_model):
    from observations.models import StationIdentifier
    from observations.queries import read_current
    from s02_support import selector

    user = django_user_model.objects.create_user("maintainer", is_superuser=True)
    product = create_product()
    epoch = create_site(product)
    first = StationIdentifier.objects.get(station=epoch.station)
    StationIdentifier.objects.create(
        station=epoch.station,
        source=product.source,
        kind="code",
        code="002",
        active_period=first.active_period,
        evidence="F second code",
    )
    args = selector(product, epoch)
    before = read_current(user.pk, args)
    assert before["count"] == 0
    ingest_batch(user.pk, product.pk, "controlled", "f-v1", [candidate(product, 1, code="002")])
    result = read_current(user.pk, args)
    assert result["count"] == 1 and result["results"][0]["site_epoch"] == epoch.pk


def test_correction_cannot_clear_an_independent_target_dispute(django_user_model):
    from decimal import Decimal

    from observations.models import MappingLink, StationObservation
    from observations.revisions import correct_mapping

    user = django_user_model.objects.create_user("maintainer", is_superuser=True)
    product = create_product()
    first = create_site(product)
    target = create_site(product, code="002", geography="B")
    original = candidate(product, 1, "10000", unit="mg/m³")
    ingest_batch(user.pk, product.pk, "original", "f-v1", [original])
    for i, n in enumerate(("10", "20")):
        ingest_batch(
            user.pk, product.pk, "B" + str(i), "f-v1", [candidate(product, 1, n, code="002")]
        )
    key = StationObservation.objects.get(site_epoch=first)
    old = key.revisions.get(is_current=True)
    proposed = candidate(product, 1, "10000", code="002", unit="µg/m³", rule=2)
    assert proposed.data.value == Decimal("10")

    def correct():
        return correct_mapping(
            user.pk,
            product.pk,
            "station",
            key.pk,
            old.pk,
            key.watermark,
            proposed,
            "F correction evidence",
        )

    assert correct() == "mapping_review_required"
    assert not MappingLink.objects.exists()
    b = StationObservation.objects.get(site_epoch=target)
    assert (
        b.disputed
        and b.revisions.count() == 2
        and b.revisions.get(is_current=True).value == Decimal("10")
    )
