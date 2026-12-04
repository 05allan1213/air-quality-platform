"""Database fixtures for signed-in projections of the project F collection ledger."""

from datetime import timedelta
from uuid import uuid4

from collection.adapters import cnemc
from collection.admission import cell_key
from collection.cnemc_jobs import PROFILE
from collection.models import Job, Run, RunItem, WorkWindow
from django.db import transaction
from observations.cnemc_sources import source_material
from observations.models import Batch, Product, Receipt, Source, SourceReference
from observations.national_source import publication_material
from observations.revisions import WriteContext, apply_observation


def collection_product(shape="S", *, connector=False):
    namespace = "cnemc.fixture" if connector else "s03.fixture"
    source, _ = Source.objects.get_or_create(namespace=namespace)
    product = Product.objects.create(
        source=source,
        shape=shape,
        level="station" if shape == "S" else "city",
        code={"S": "station-city-hour", "L": "city-list-hour"}[shape] if connector else shape,
        family="F",
        synthetic=True,
        contract_version=cnemc.VERSION if connector else "s03.f.v1",
        source_timezone=cnemc.TIMEZONE if connector else "UTC",
    )
    if connector:
        materials = (
            publication_material()[namespace]
            if shape == "L"
            else source_material(product, cnemc.PRODUCTS[product.code])
        )
        product.source_reference, _ = SourceReference.objects.get_or_create(
            source=source, **materials[0]
        )
        product.save(update_fields=["source_reference"])
    return product


def collection_window(actor, product, city, at, *, expected=None, standard=None):
    scope_key = f"city:{city.pk}" if city is not None else "national"
    profile = PROFILE if product.source.namespace == "cnemc.fixture" else "f-exact-v1"
    job = Job.objects.create(
        product=product,
        city=city,
        executor=actor,
        profile=profile,
        standard=standard or {},
        cadence_seconds=3600,
    )
    window = WorkWindow.objects.create(
        product=product,
        scope_key=scope_key,
        profile=profile,
        target_start=at,
        target_end=at + timedelta(hours=1),
        expected=expected,
        standard=standard or {},
    )
    return job, window


def collection_run(job, window, **fields):
    product = job.product
    return Run.objects.create(
        job=job,
        window=window,
        actor=job.executor,
        executor=job.executor,
        endpoint=cnemc.PRODUCTS.get(product.code, ""),
        reason="manual",
        source_reference_id=product.source_reference_id,
        **fields,
    )


@transaction.atomic
def collect(job, window, contributions, fetched_at, *, finished=True):
    """Store normalized F candidates through the revision writer and collection constraints."""
    product = Product.objects.select_for_update().get(pk=job.product_id)
    batch = Batch.objects.create(
        product=product,
        profile=job.profile,
        fetched_at=fetched_at,
        acquired_at=fetched_at,
        source_reference_id=product.source_reference_id,
    )
    run = collection_run(
        job,
        window,
        status="finished" if finished else "running",
        batch=batch,
        request_state="responded",
        started_at=fetched_at,
        fetched_at=fetched_at,
        reserved_at=fetched_at,
        finished_at=fetched_at if finished else None,
        owner=uuid4(),
        generation=1,
    )
    context = WriteContext(product, job.executor_id, batch, current_collection_input=True)
    items = {}
    for ordinal, (entity, candidate) in enumerate(contributions, start=1):
        reading = candidate.data
        at = reading.time.observed_at_utc
        key = cell_key(entity.pk, at, reading.indicator)
        if key not in items:
            accepted = not window.items.filter(item_key=key, accepted=True).exists()
            items[key] = RunItem.objects.create(
                run=run,
                window=window,
                item_key=key,
                object_code=reading.object_code,
                indicator=reading.indicator,
                observed_at=at,
                generation=run.generation,
                owner=run.owner,
                status="accepted" if accepted else "reread",
                accepted=accepted,
            )
        observation, _, _ = apply_observation(context, candidate, ordinal)
        assert entity.pk == (
            observation.site_epoch_id if product.level == "station" else observation.city_id
        )
        receipt = Receipt.objects.get(batch=batch, ordinal=ordinal)
        receipt.collection_item = items[key]
        receipt.save(update_fields=["collection_item"])
    run.manifest_count = len(items)
    run.save(update_fields=["manifest_count"])
    return run
