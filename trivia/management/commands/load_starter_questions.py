from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError

from trivia.forms import QuestionUploadForm

FILE = Path(__file__).resolve().parents[2] / 'data' / 'starter_questions.csv'


class Command(BaseCommand):
    help = 'Load the starter set of Etinan questions. Safe to run again: existing questions are skipped.'

    def handle(self, **options):
        form = QuestionUploadForm({}, {'file': SimpleUploadedFile(FILE.name, FILE.read_bytes())})
        if not form.is_valid():
            raise CommandError(form.errors.as_text())
        self.stdout.write('Added %d, skipped %d.' % form.save(None))
