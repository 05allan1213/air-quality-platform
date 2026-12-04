from argparse import ArgumentTypeError
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from samples.normalization import Rejected

from observations.policy import Denied
from observations.shenzhen_daily import InvalidSnapshot, import_file


def local_day(value):
    try:
        day = date.fromisoformat(value)
        if value == day.isoformat():
            return day
    except ValueError:
        pass
    raise ArgumentTypeError("expected YYYY-MM-DD")


class Command(BaseCommand):
    help = "Import an authorized local Shenzhen city AQI daily projection using existing rights."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        parser.add_argument("--file", required=True, type=Path)
        parser.add_argument("--date-from", required=True, type=local_day, help="First local day")
        parser.add_argument(
            "--date-until", required=True, type=local_day, help="Exclusive end local day"
        )

    def handle(self, *args, actor, file, date_from, date_until, **options):
        user_id = (
            get_user_model()
            .objects.filter(username=actor, is_active=True)
            .values_list("pk", flat=True)
            .first()
        )
        if user_id is None:
            raise CommandError("permission_denied")
        try:
            batch, created = import_file(user_id, file, date_from=date_from, date_until=date_until)
        except (Denied, Rejected) as exc:
            raise CommandError(exc.code) from None
        except InvalidSnapshot as exc:
            raise CommandError(str(exc)) from None
        except (OSError, ValueError):
            raise CommandError("private_local_input_required") from None
        return f"{batch.pk} {'imported' if created else 'replayed'}"
