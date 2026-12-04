from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Retired. Use import_shenzhen_daily --actor USER for automatic dataset registration."

    def run_from_argv(self, argv):
        self.stderr.write(self.help)
        raise SystemExit(2)

    def handle(self, *args, **options):
        raise CommandError(self.help)
