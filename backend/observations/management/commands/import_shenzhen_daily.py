from argparse import ArgumentTypeError
from datetime import date
from pathlib import Path

from collection.adapters.transport import WireError
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from samples.normalization import Rejected

from observations.policy import Denied
from observations.shenzhen_daily import InvalidSnapshot, import_file, import_preview


def local_day(value):
    try:
        day = date.fromisoformat(value)
        if value == day.isoformat():
            return day
    except ValueError:
        pass
    raise ArgumentTypeError("expected YYYY-MM-DD")


class Command(BaseCommand):
    help = "Import the reviewed Shenzhen city AQI preview or a private verified copy."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        parser.add_argument("--file", type=Path, help="Use a private verified preview projection")
        parser.add_argument("--date-from", type=local_day, help="First local day")
        parser.add_argument("--date-until", type=local_day, help="Exclusive end local day")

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
            if file is None:
                if date_from is not None or date_until is not None:
                    raise CommandError("date_bounds_require_file")
                batch, created = import_preview(user_id)
            else:
                if date_from is None or date_until is None:
                    raise CommandError("file_requires_date_bounds")
                batch, created = import_file(
                    user_id, file, date_from=date_from, date_until=date_until
                )
        except (Denied, Rejected, WireError) as exc:
            raise CommandError(exc.code) from None
        except InvalidSnapshot as exc:
            raise CommandError(str(exc)) from None
        except (OSError, ValueError):
            raise CommandError("private_local_input_required") from None
        return f"{batch.pk} {'imported' if created else 'replayed'}"
