"""Clean up expired user research metadata in bounded batches."""

from django.db import transaction

from .policy import clock


@transaction.atomic
def cleanup_expired(limit=200):
    from accounts.models import ExportTicket, SavedQuery

    now = clock()
    expired = list(
        SavedQuery.objects.select_for_update(skip_locked=True)
        .filter(baseline_until__lte=now)
        .exclude(baseline="")
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    SavedQuery.objects.filter(pk__in=expired).update(
        baseline="", baseline_basis=[], baseline_until=None
    )
    ids = list(
        ExportTicket.objects.select_for_update(skip_locked=True)
        .filter(expires_at__lte=now)
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    ExportTicket.objects.filter(pk__in=ids).delete()
    return len(ids), len(expired)
