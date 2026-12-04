from datetime import datetime

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from observations.policy import Denied
from observations.shenzhen_catalog import USES, confirm_use, register_city, register_product

from .import_shenzhen_daily import local_day


class Command(BaseCommand):
    help = (
        "Register Shenzhen D product, explicitly confirm one use, or register its city directory."
    )

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        modes = parser.add_subparsers(dest="mode", required=True)
        modes.add_parser("product")
        grant = modes.add_parser("confirm-use")
        city = modes.add_parser("city")
        for mode in (grant, city):
            mode.add_argument("--date-from", required=True, type=local_day)
            mode.add_argument("--date-until", required=True, type=local_day)
        grant.add_argument("--use", required=True, choices=USES)
        grant.add_argument("--basis", required=True, help="Identifier of the verified use basis")
        grant.add_argument("--valid-until", required=True, type=datetime.fromisoformat)

    def handle(self, *args, actor, mode, **options):
        user_id = (
            get_user_model()
            .objects.filter(username=actor, is_active=True)
            .values_list("pk", flat=True)
            .first()
        )
        if user_id is None:
            raise CommandError("permission_denied")
        try:
            if mode == "product":
                return str(register_product(user_id).pk)
            span = (options["date_from"], options["date_until"])
            if mode == "city":
                return str(register_city(user_id, *span).pk)
            return str(
                confirm_use(
                    user_id, options["use"], *span, options["valid_until"], options["basis"]
                ).pk
            )
        except Denied as exc:
            raise CommandError(exc.code) from None
