import sys
from contextlib import nullcontext
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from runtime_files import StartupError, local_binary
from samples.normalization import Rejected

from observations.history import stage_uci
from observations.import_uci import MAX_ARCHIVE_BYTES
from observations.policy import Denied


class Command(BaseCommand):
    help = "Verify the official UCI ZIP and stage it in private volatile Worker storage."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        parser.add_argument(
            "--archive",
            type=Path,
            help="read the official ZIP from a local file instead of binary stdin",
        )

    def handle(self, *args, actor, archive=None, **options):
        user = get_user_model().objects.filter(username=actor, is_active=True).first()
        if user is None:
            raise CommandError("permission_denied")
        try:
            with (
                local_binary(archive, MAX_ARCHIVE_BYTES)
                if archive is not None
                else nullcontext(sys.stdin.buffer)
            ) as stream:
                return str(stage_uci(user.pk, stream))
        except (StartupError, OSError):
            raise CommandError(
                "a local regular UCI archive on a non-redirected path is required"
            ) from None
        except (Denied, Rejected) as exc:
            raise CommandError(exc.code) from None
