from django.core.management.base import BaseCommand, CommandError

from trivia import payouts
from trivia.phones import normalise_phone


class Command(BaseCommand):
    help = 'Send REAL airtime to one number, to check that the provider account still works.'

    def add_arguments(self, parser):
        parser.add_argument('phone')
        parser.add_argument('--amount', type=int, default=50)
        parser.add_argument('--confirm', action='store_true', help='Required: this spends real money.')

    def handle(self, phone, amount, confirm, **options):
        number = normalise_phone(phone)
        if not number:
            raise CommandError('That is not a Nigerian mobile number.')
        if not payouts.has_credentials():
            raise CommandError('Set ERC_USER and ERC_PASS first.')
        if not confirm:
            raise CommandError('This would send N%s to %s. Add --confirm to do it.' % (amount, number))
        try:
            reference = payouts.send_airtime(number, amount, 'Test from Free Airtime Trivia.')
        except (payouts.NotSent, payouts.Rejected, payouts.Uncertain) as error:
            raise CommandError('%s: %s' % (type(error).__name__, error))
        self.stdout.write(self.style.SUCCESS('Sent. Provider reference: %s' % reference))
