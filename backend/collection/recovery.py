"""Identify a missing cell in an exact, registered fixture window."""

from django.db.models import Q


def missing(window):
    if (
        window.profile != "f-exact-v1"
        or window.expected is None
        or window.disposed
        or window.owner
        or window.runs.filter(status__in=("pending", "running")).exists()
    ):
        return False
    # A reported rejected value or disputed candidate is received, not a missing publication.
    received = window.items.filter(
        Q(accepted=True, receipts__isnull=False) | Q(status="rejected")
    ).values_list("item_key", flat=True)
    return bool(set(window.expected).difference(received))
