import datetime
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from .terms import DRAFT_TERMS


class Difficulty(models.TextChoices):
    EASY = 'easy', 'Easy'
    MEDIUM = 'medium', 'Medium'
    HARD = 'hard', 'Hard'


class Letter(models.TextChoices):
    A = 'A', 'A'
    B = 'B', 'B'
    C = 'C', 'C'
    D = 'D', 'D'


def default_end():
    """End of 2 February 2027, Lagos time."""
    return timezone.make_aware(datetime.datetime(2027, 2, 2, 23, 59, 59))


class Campaign(models.Model):
    """The single row of settings that staff edit in the portal."""
    party_name = models.CharField(max_length=100, default='Allied Peoples Movement')
    party_short_name = models.CharField(max_length=12, default='APM')
    logo = models.ImageField(upload_to='campaign/', blank=True)
    song = models.FileField(
        'background song', upload_to='campaign/', blank=True,
        validators=[FileExtensionValidator(['mp3', 'm4a', 'ogg', 'wav'])],
    )
    website_url = models.URLField('website', default='https://www.etinansc.com')
    starts_at = models.DateTimeField('launch', null=True, blank=True)
    ends_at = models.DateTimeField('closes', default=default_end)
    terms = models.TextField('terms and conditions', default=DRAFT_TERMS)
    games_per_3_hours = models.PositiveIntegerField('games allowed per player every 3 hours', default=20)
    payouts_enabled = models.BooleanField('send airtime to winners automatically', default=False)

    def __str__(self):
        return 'Campaign settings'

    @classmethod
    def current(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def clean(self):
        if self.starts_at and self.ends_at and self.starts_at >= self.ends_at:
            raise ValidationError({'ends_at': 'The closing date must be after the launch date.'})

    @property
    def state(self):
        now = timezone.now()
        if self.starts_at and now < self.starts_at:
            return 'upcoming'
        return 'closed' if now > self.ends_at else 'open'


class Ward(models.Model):
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class WhitelistedNumber(models.Model):
    phone = models.CharField(max_length=13, unique=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-added_at', 'phone']

    def __str__(self):
        return self.phone


class Player(models.Model):
    """What a person tells us when they register."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='player')
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT)
    village = models.CharField(max_length=100)
    terms_accepted_at = models.DateTimeField()

    def __str__(self):
        return str(self.user)


class GameMode(models.Model):
    """How many questions of each difficulty a mode draws, the time and the prize."""
    slug = models.CharField(max_length=10, choices=Difficulty.choices, unique=True)
    order = models.PositiveSmallIntegerField(default=0)
    easy_count = models.PositiveSmallIntegerField('easy questions', default=0)
    medium_count = models.PositiveSmallIntegerField('medium questions', default=0)
    hard_count = models.PositiveSmallIntegerField('hard questions', default=0)
    seconds = models.PositiveSmallIntegerField(default=60, validators=[MinValueValidator(10)])
    reward = models.PositiveIntegerField('airtime (naira)')

    class Meta:
        ordering = ['order']

    def __str__(self):
        return self.name

    @property
    def name(self):
        return self.get_slug_display()

    @property
    def mix(self):
        return {'easy': self.easy_count, 'medium': self.medium_count, 'hard': self.hard_count}

    @property
    def question_count(self):
        return sum(self.mix.values())

    def clean(self):
        if not self.question_count:
            raise ValidationError('A mode needs at least one question.')


class Question(models.Model):
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices, db_index=True)
    text = models.TextField('question')
    option_a = models.CharField('A', max_length=250)
    option_b = models.CharField('B', max_length=250)
    option_c = models.CharField('C', max_length=250)
    option_d = models.CharField('D', max_length=250)
    answer = models.CharField('correct answer', max_length=1, choices=Letter.choices)
    is_active = models.BooleanField('in play', default=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return self.text[:80]

    @property
    def options(self):
        return [('A', self.option_a), ('B', self.option_b), ('C', self.option_c), ('D', self.option_d)]

    def clean(self):
        values = [' '.join((text or '').split()).casefold() for _, text in self.options]
        if all(values) and len(set(values)) < 4:
            raise ValidationError('The four options must all be different.')


class Game(models.Model):
    class Status(models.TextChoices):
        PLAYING = 'playing', 'In progress'
        WON = 'won', 'Completed'
        LOST = 'lost', 'Not completed'
        TIMEOUT = 'timeout', 'Out of time'
        ABANDONED = 'abandoned', 'Abandoned'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='games')
    mode = models.ForeignKey(GameMode, on_delete=models.PROTECT)
    # Copied from the mode, so editing a mode never changes a game under way.
    seconds = models.PositiveSmallIntegerField()
    prize = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PLAYING)
    score = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-started_at']


class GameQuestion(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name='questions')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='+')
    position = models.PositiveSmallIntegerField()
    correct_letter = models.CharField(max_length=1, choices=Letter.choices)
    given_letter = models.CharField(max_length=1, choices=Letter.choices, blank=True)

    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['game', 'position'], name='one_question_per_position')]


class Reward(models.Model):
    """Airtime owed to a number. `phone` is unique: one win per number, enforced by the database."""
    class Status(models.TextChoices):
        PENDING = 'pending', 'Waiting to send'
        SENDING = 'sending', 'Sending'
        PAID = 'paid', 'Sent'
        FAILED = 'failed', 'Failed'
        REVIEW = 'review', 'Check with provider'

    phone = models.CharField(max_length=13, unique=True)
    game = models.OneToOneField(Game, null=True, on_delete=models.SET_NULL, related_name='reward')
    mode_name = models.CharField(max_length=10)
    amount = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reference = models.CharField(max_length=100, blank=True)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
