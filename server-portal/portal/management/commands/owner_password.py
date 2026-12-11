import getpass
import sys
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError


class Command(BaseCommand):
    help = 'Set the central adam password privately; store only its Argon2 hash'

    def add_arguments(self, parser):
        parser.add_argument('--stdin', action='store_true', help='Private installer pipe, never command-line password')

    def handle(self, *args, **options):
        value = sys.stdin.readline().removesuffix('\n') if options['stdin'] else getpass.getpass('New portal password (12+ characters): ')
        if not options['stdin'] and value != getpass.getpass('Repeat portal password: '):
            raise CommandError('Passwords do not match; unchanged')
        try:
            validate_password(value)
        except ValidationError as error:
            raise CommandError('; '.join(error.messages)) from None
        user, _ = get_user_model().objects.get_or_create(username='adam')
        user.is_active = True
        user.set_password(value)
        user.save()
        self.stdout.write('Central password hash saved; previous sessions are invalidated. SSH password unchanged.')
