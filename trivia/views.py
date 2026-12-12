import json

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import LoginForm, ProfileForm, RegisterForm
from .game import NOT_ELIGIBLE, CannotPlay, finish_game, is_eligible, start_game
from .models import Game, GameMode, Player, Reward


def needs_profile(user):
    return not user.is_staff and not Player.objects.filter(user=user).exists()


def home(request):
    modes = GameMode.objects.all()
    if not request.user.is_authenticated:
        return render(request, 'trivia/landing.html', {'modes': modes})
    if needs_profile(request.user):
        return redirect('complete_profile')
    return render(request, 'trivia/modes.html', {
        'modes': modes,
        'reward': Reward.objects.filter(phone=request.user.phone_number).first(),
        'eligible': request.user.is_staff or is_eligible(request.user.phone_number),
        'not_eligible': NOT_ELIGIBLE,
    })


def register(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.save())
        messages.success(request, 'You have successfully been registered! Please select Easy, Medium or Hard mode')
        return redirect('home')
    return render(request, 'trivia/register.html', {
        'form': form, 'not_eligible': form.has_error('phone', 'not_eligible')})


def login_view(request):
    form = LoginForm(request.POST or None)
    target = request.POST.get('next') or request.GET.get('next') or ''
    if request.method == 'POST' and form.is_valid():
        login(request, form.user)
        safe = url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
        return redirect(target if safe else 'home')
    return render(request, 'trivia/login.html', {'form': form, 'next': target})


@require_POST
def logout_view(request):
    logout(request)
    return redirect('home')


@login_required
def complete_profile(request):
    """For accounts created before ward, village and terms were asked for."""
    if not needs_profile(request.user):
        return redirect('home')
    form = ProfileForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save_player(request.user)
        return redirect('home')
    return render(request, 'trivia/complete_profile.html', {'form': form})


def terms(request):
    return render(request, 'trivia/terms.html')


@login_required
def play(request, mode):
    if needs_profile(request.user):
        return redirect('complete_profile')
    return render(request, 'trivia/play.html', {
        'mode': get_object_or_404(GameMode, slug=mode),
        'already_won': Reward.objects.filter(phone=request.user.phone_number).exists(),
    })


@require_POST
def start(request, mode):
    if not request.user.is_authenticated or needs_profile(request.user):
        return JsonResponse({'error': 'Please log in again to play.'}, status=403)
    try:
        game, questions = start_game(request.user, get_object_or_404(GameMode, slug=mode))
    except CannotPlay as error:
        return JsonResponse({'error': str(error)}, status=409)
    return JsonResponse({
        'game': str(game.pk), 'seconds': game.seconds,
        'questions': [{'text': q.text, 'options': dict(q.options)} for q in questions],  # never the answer
    })


@require_POST
def submit(request, game_id):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Please log in again.'}, status=403)
    try:
        answers = json.loads(request.body)['answers']
        if not isinstance(answers, list):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'error': 'Those answers could not be read.'}, status=400)
    try:
        game = finish_game(request.user, game_id, answers)
    except Game.DoesNotExist:
        return JsonResponse({'error': 'Game not found.'}, status=404)
    return JsonResponse({'result': '/game/%s/' % game.pk})


@login_required
def result(request, game_id):
    game = get_object_or_404(Game.objects.select_related('mode'), pk=game_id, user=request.user)
    if game.status in (Game.Status.PLAYING, Game.Status.ABANDONED):
        return redirect('play', mode=game.mode.slug)
    return render(request, 'trivia/result.html', {
        'game': game, 'total': game.questions.count(), 'reward': Reward.objects.filter(game=game).first()})
