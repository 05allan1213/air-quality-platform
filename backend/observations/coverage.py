"""Independent, disclosable directory evidence for an explicit station window."""

from datetime import timedelta

from .models import SiteEpoch
from .normalization import WINDOWS
from .selection import TICK


def outside_registered_epochs(ctx, product, ids, indicators, window, start, end):
    if product.level != "station":
        return False
    epochs = list(
        SiteEpoch.objects.filter(
            pk__in=ids,
            station__source_id=product.source_id,
            city__source_id=product.source_id,
            certainty__in=("confirmed", "documented"),
        ).select_related("city")
    )
    if len(epochs) != len(ids):
        return False
    authorized = ctx.scope(product, indicators, ids, fields={"catalog"})
    disclosed_epochs = {s.entity_id for s in authorized.segments}
    for epoch in epochs:
        period = epoch.active_period
        # This only certifies whole windows outside a known site. Ambiguity remains unavailable.
        after_end = period.upper and start >= period.upper + (
            TICK if WINDOWS[window][1] == "right" else timedelta(0)
        )
        if epoch.pk not in disclosed_epochs or not (end <= period.lower or after_end):
            return False
    return True
