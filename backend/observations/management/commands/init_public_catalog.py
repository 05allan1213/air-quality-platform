from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from observations.dataset_reads import national_catalog
from observations.models import Product, Source


class Command(BaseCommand):
    help = "Initialize the national product identity, without fetching or enabling a job."

    @transaction.atomic
    def handle(self, *args, **options):
        source, _ = Source.objects.get_or_create(namespace="cnemc", defaults={"publisher": "CNEMC"})
        product, _ = Product.objects.get_or_create(
            source=source,
            code="city-list-hour",
            defaults={
                "family": "L",
                "shape": "L",
                "level": "city",
                "contract_version": "cnemc.hour.v1",
                "source_timezone": "Asia/Shanghai",
                "evidence": "https://air.cnemc.cn:18007/About/Index",
                "attribution": "CNEMC national urban air quality real-time publication",
            },
        )
        if not national_catalog(product):
            raise CommandError("existing_national_product_mismatch")
        self.stdout.write(str(product.pk))
