import json
from pathlib import Path
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from observations.directory_evidence import record, show
from observations.policy import Denied

MAX_BYTES = 8192


class Command(BaseCommand):
    help = "Record independent catalogue evidence or read the named operator's receipt."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--record", type=Path, metavar="JSON_FILE")
        mode.add_argument("--show", type=UUID, metavar="ACTION_ID")

    def handle(self, *args, actor, **options):
        actor_id = (
            get_user_model()
            .objects.filter(username=actor, is_active=True)
            .values_list("pk", flat=True)
            .first()
        )
        if actor_id is None:
            raise CommandError("permission_denied")
        try:
            if path := options["record"]:
                with Path(path).open("rb") as document:
                    content = document.read(MAX_BYTES + 1)
                if len(content) > MAX_BYTES:
                    raise CommandError("invalid_request")
                try:
                    material = json.loads(content.decode("utf-8"))
                except (UnicodeError, RecursionError, ValueError):
                    raise CommandError("invalid_request") from None
                result = record(actor_id, material)
            else:
                result = show(actor_id, options["show"])
        except OSError:
            raise CommandError("invalid_request") from None
        except Denied as exc:
            raise CommandError(exc.code) from None
        return json.dumps(result, ensure_ascii=False, sort_keys=True)
