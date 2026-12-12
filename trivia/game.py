"""The rules of the game: who may play, which questions they get, and who wins."""
import random
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Campaign, Game, GameQuestion, Question, Reward, WhitelistedNumber

NOT_ELIGIBLE = 'Sorry, only people physically resident in Etinan State Constituency are eligible to participate.'
# Extra seconds allowed for a slow phone connection to deliver the answers.
NETWORK_GRACE = 5


class CannotPlay(Exception):
    """Raised with a message that can be shown to the player."""


def is_eligible(phone):
    return bool(phone) and WhitelistedNumber.objects.filter(phone=phone).exists()


def choose_questions(user, mode):
    """Draw exactly the mode's mix, preferring questions this player has not seen."""
    seen = set(GameQuestion.objects.filter(game__user=user).values_list('question_id', flat=True))
    chosen = []
    for difficulty, count in mode.mix.items():
        ids = list(Question.objects.filter(is_active=True, difficulty=difficulty).values_list('id', flat=True))
        if len(ids) < count:
            raise CannotPlay('%s mode is being refreshed with new questions. Please try again later.' % mode.name)
        random.shuffle(ids)
        ids.sort(key=lambda pk: pk in seen)  # stable sort: unseen first, still shuffled
        chosen += ids[:count]
    random.shuffle(chosen)
    found = Question.objects.in_bulk(chosen)
    return [found[pk] for pk in chosen]


def start_game(user, mode):
    campaign = Campaign.current()
    if not user.is_staff:
        if not is_eligible(user.phone_number):
            raise CannotPlay(NOT_ELIGIBLE)
        if campaign.state == 'upcoming':
            raise CannotPlay('The trivia has not opened yet.')
        if campaign.state == 'closed':
            raise CannotPlay('The trivia has closed. Thank you for playing.')
        since = timezone.now() - timedelta(hours=3)
        if user.games.filter(started_at__gte=since).count() >= campaign.games_per_3_hours:
            raise CannotPlay('You have played a lot in the last 3 hours. Take a break and come back later.')
    questions = choose_questions(user, mode)
    with transaction.atomic():
        user.games.filter(status=Game.Status.PLAYING).update(status=Game.Status.ABANDONED, finished_at=timezone.now())
        game = Game.objects.create(user=user, mode=mode, seconds=mode.seconds, prize=mode.reward)
        GameQuestion.objects.bulk_create([
            GameQuestion(game=game, question=q, position=i, correct_letter=q.answer)
            for i, q in enumerate(questions, 1)
        ])
    return game, questions


def finish_game(user, game_id, answers):
    """Mark a game once. `answers` is a list of letters in question order."""
    with transaction.atomic():
        game = Game.objects.select_for_update().select_related('mode').get(pk=game_id, user=user)
        if game.status != Game.Status.PLAYING:
            return game
        game.finished_at = timezone.now()
        rows = list(game.questions.all())
        for row, letter in zip(rows, answers):
            row.given_letter = letter if letter in ('A', 'B', 'C', 'D') else ''
        GameQuestion.objects.bulk_update(rows, ['given_letter'])
        game.score = sum(row.given_letter == row.correct_letter for row in rows)
        late = game.finished_at > game.started_at + timedelta(seconds=game.seconds + NETWORK_GRACE)
        if late or any(not row.given_letter for row in rows):
            game.status = Game.Status.TIMEOUT
        elif game.score == len(rows):
            game.status = Game.Status.WON
        else:
            game.status = Game.Status.LOST
        game.save()
        if game.status == Game.Status.WON:
            award(game)
    return game


def award(game):
    """Create the airtime reward, unless this number has already earned one."""
    user = game.user
    if user.is_staff or not is_eligible(user.phone_number) or Campaign.current().state != 'open':
        return None
    try:
        with transaction.atomic():
            return Reward.objects.create(
                phone=user.phone_number, game=game, mode_name=game.mode.name, amount=game.prize)
    except IntegrityError:
        return None
