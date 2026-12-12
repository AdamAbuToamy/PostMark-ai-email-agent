"""Rotate the read-only machine credential; stdout must be captured securely."""
import hashlib
import os
import secrets
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help='Rotate monitor token. Pipe directly to a secure credential store; never to logs.'
    def add_arguments(self,parser):parser.add_argument('--issue-to-pipe',action='store_true')
    def handle(self,*args,**options):
        if not options['issue_to_pipe'] or self.stdout.isatty():
            raise CommandError('Use --issue-to-pipe with a secure credential-store consumer')
        token=secrets.token_hex(32)
        target=settings.STATE/'monitor-token.sha256'
        temporary=target.with_suffix('.next')
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as stream:stream.write(hashlib.sha256(token.encode()).hexdigest())
        os.replace(temporary,target)
        self.stdout.write(token)
