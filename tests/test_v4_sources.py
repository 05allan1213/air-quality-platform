from datetime import date

import pytest
from django.db import IntegrityError, transaction
from observations.models import Batch, Product, Source, SourceReference


def reference(source, version):
    return SourceReference.objects.create(
        source=source,
        version=version,
        dataset="hourly",
        source_url="https://example.test/fixture",
        checked_on=date(2026, 12, 4),
        credit="F",
        use_basis="Self-authored fixture",
        scope="Local test",
    )


@pytest.mark.django_db
def test_original_batch_reference_survives_a_new_dataset_version():
    source = Source.objects.create(namespace="fixture.reference", publisher="F")
    product = Product.objects.create(
        source=source, code="L", family="F", shape="L", level="city", synthetic=True
    )
    old = Batch.objects.create(product=product, profile="F")
    first = reference(source, "1")
    second = reference(source, "2")
    foreign = Source.objects.create(namespace="fixture.other", publisher="F")
    unrelated = reference(foreign, "1")
    with pytest.raises(IntegrityError), transaction.atomic():
        Product.objects.filter(pk=product.pk).update(source=foreign)
    batch = Batch.objects.create(product=product, profile="F", source_reference=first)
    Product.objects.filter(pk=product.pk).update(source_reference=second)
    with pytest.raises(IntegrityError), transaction.atomic():
        SourceReference.objects.filter(pk=first.pk).update(scope="Changed scope")
    with pytest.raises(IntegrityError), transaction.atomic():
        Batch.objects.filter(pk=batch.pk).update(source_reference=second)
    with pytest.raises(IntegrityError), transaction.atomic():
        Batch.objects.filter(pk=batch.pk).update(source_reference=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        Batch.objects.create(product=product, profile="F", source_reference=unrelated)
    with pytest.raises(IntegrityError), transaction.atomic():
        Product.objects.filter(pk=product.pk).update(source_reference=unrelated)
    old.refresh_from_db()
    batch.refresh_from_db()
    assert old.source_reference_id is None
    assert batch.source_reference_id == first.pk
