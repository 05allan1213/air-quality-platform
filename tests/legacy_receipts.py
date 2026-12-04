"""Read the physical V3 archive in migration and zero-approval regression checks."""

from django.db import connection


def grant_count(product=None):
    with connection.cursor() as cursor:
        if product is None:
            cursor.execute("SELECT count(*) FROM observations_usegrant")
        else:
            cursor.execute(
                "SELECT count(*) FROM observations_usegrant WHERE product_id = %s", [product.pk]
            )
        return cursor.fetchone()[0]
