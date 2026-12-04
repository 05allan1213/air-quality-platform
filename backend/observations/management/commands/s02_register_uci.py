from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from observations.policy import Denied
from observations.uci_catalog import register_uci


class Command(BaseCommand):
    help = "Register the official UCI 501 archive source and the selected reporting sites."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)

    def handle(self, *args, actor, **options):
        user = get_user_model().objects.filter(username=actor, is_active=True).first()
        if user is None:
            raise CommandError("permission_denied")
        try:
            return str(register_uci(user.pk).pk)
        except Denied as exc:
            raise CommandError(exc.code) from None
