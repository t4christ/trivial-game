"""The staff portal: questions, approved numbers, players, winners and settings."""
import csv

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import CampaignForm, GameModeFormSet, NumbersForm, QuestionForm, QuestionUploadForm, WardFormSet
from .models import Campaign, Difficulty, Game, GameMode, Player, Question, Reward, Ward, WhitelistedNumber
from .payouts import has_credentials
from .phones import local_format

staff_only = user_passes_test(lambda user: user.is_staff)


def page_of(request, items, size=50):
    return Paginator(items, size).get_page(request.GET.get('page'))


def safe_cell(value):
    """Stop spreadsheets from running player-supplied text as a formula."""
    text = str(value)
    return "'" + text if text[:1] in '=+-@\t\r' and text[:1] else text


def csv_file(name, header, rows):
    response = HttpResponse('﻿', content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="%s.csv"' % name
    writer = csv.writer(response)
    writer.writerow(header)
    writer.writerows([safe_cell(v) for v in row] for row in rows)
    return response


@staff_only
def dashboard(request):
    active = dict(Question.objects.filter(is_active=True).values_list('difficulty').annotate(Count('id')))
    pools = [{'name': d.label, 'slug': d.value, 'count': active.get(d.value, 0)} for d in Difficulty]
    modes = [{'mode': m, 'ready': all(active.get(d, 0) >= n for d, n in m.mix.items())} for m in GameMode.objects.all()]
    S = Reward.Status
    return render(request, 'trivia/staff/dashboard.html', {
        'tab': 'dashboard', 'pools': pools, 'modes': modes, 'credentials': has_credentials(),
        'numbers': WhitelistedNumber.objects.count(), 'players': Player.objects.count(),
        'games': Game.objects.filter(user__is_admin=False).count(), 'winners': Reward.objects.count(),
        'sent': Reward.objects.filter(status=S.PAID).aggregate(n=Sum('amount'))['n'] or 0,
        'waiting': Reward.objects.filter(status=S.PENDING).count(),
        'problems': Reward.objects.filter(status__in=[S.FAILED, S.REVIEW]).count(),
    })


@staff_only
def questions(request):
    items = Question.objects.all()
    difficulty, search, show = (request.GET.get(k, '') for k in ('difficulty', 'q', 'show'))
    if difficulty in Difficulty.values:
        items = items.filter(difficulty=difficulty)
    if search:
        items = items.filter(text__icontains=search)
    items = items.filter(is_active=show != 'retired')
    return render(request, 'trivia/staff/questions.html', {
        'tab': 'questions', 'page': page_of(request, items), 'difficulties': Difficulty.choices,
        'difficulty': difficulty, 'search': search, 'show': show})


@staff_only
def question_edit(request, pk=None):
    question = get_object_or_404(Question, pk=pk) if pk else None
    form = QuestionForm(request.POST or None, instance=question)
    if request.method == 'POST' and form.is_valid():
        if not pk:
            form.instance.created_by = request.user
        form.save()
        messages.success(request, 'Question saved.')
        return redirect('staff_question_add' if 'another' in request.POST else 'staff_questions')
    return render(request, 'trivia/staff/question_form.html', {'tab': 'questions', 'form': form, 'question': question})


@staff_only
@require_POST
def question_toggle(request, pk):
    question = get_object_or_404(Question, pk=pk)
    question.is_active = not question.is_active
    question.save(update_fields=['is_active'])
    messages.success(request, 'Question put back in play.' if question.is_active else 'Question retired.')
    return redirect('staff_questions')


@staff_only
def question_upload(request):
    form = QuestionUploadForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        added, skipped = form.save(request.user)
        messages.success(request, '%d questions added.%s' % (
            added, ' %d were already in play and were skipped.' % skipped if skipped else ''))
        return redirect('staff_questions')
    return render(request, 'trivia/staff/question_upload.html', {'tab': 'questions', 'form': form})


@staff_only
def question_template(request):
    return csv_file('question-template', QuestionUploadForm.COLUMNS, [
        ['Easy', 'What is the headquarters of Etinan Local Government Area?', 'Uyo', 'Etinan', 'Eket', 'Abak', 'B']])


@staff_only
def numbers(request):
    form = NumbersForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        added = form.save(request.user)
        messages.success(request, '%d numbers added. %d were already on the list.' % (added, len(form.valid) - added))
        if form.invalid:
            messages.error(request, '%d entries are not Nigerian mobile numbers and were left out: %s' % (
                len(form.invalid), ', '.join(form.invalid[:10])))
        return redirect('staff_numbers')
    search = ''.join(c for c in request.GET.get('q', '') if c.isdigit()).removeprefix('234').lstrip('0')
    items = WhitelistedNumber.objects.filter(phone__contains=search)
    page = page_of(request, items)
    phones = [n.phone for n in page]
    registered = set(Player.objects.filter(user__phone_number__in=phones).values_list('user__phone_number', flat=True))
    won = set(Reward.objects.filter(phone__in=phones).values_list('phone', flat=True))
    for number in page:
        number.state = 'Won' if number.phone in won else 'Registered' if number.phone in registered else 'Not registered'
    return render(request, 'trivia/staff/numbers.html', {
        'tab': 'numbers', 'form': form, 'page': page, 'search': request.GET.get('q', '')})


@staff_only
@require_POST
def number_remove(request, pk):
    get_object_or_404(WhitelistedNumber, pk=pk).delete()
    messages.success(request, 'Number removed. It can no longer play.')
    return redirect('staff_numbers')


@staff_only
def players(request):
    search = request.GET.get('q', '').strip()
    items = Player.objects.select_related('user', 'ward').annotate(
        games=Count('user__games'), completed=Count('user__games', filter=Q(user__games__status=Game.Status.WON)),
    ).order_by('-user__created_at')
    if search:
        digits = ''.join(c for c in search if c.isdigit()).lstrip('0')
        match = Q(village__icontains=search) | Q(ward__name__icontains=search)
        items = items.filter(match | Q(user__phone_number__contains=digits) if digits else match)
    if 'export' in request.GET:
        return csv_file('players', ['Phone', 'Ward', 'Village', 'Registered', 'Games', 'Completed'], (
            [local_format(p.user.phone_number), p.ward, p.village, p.user.created_at.strftime('%Y-%m-%d'), p.games, p.completed]
            for p in items))
    return render(request, 'trivia/staff/players.html', {'tab': 'players', 'page': page_of(request, items), 'search': search})


@staff_only
def winners(request):
    items = Reward.objects.all()
    status = request.GET.get('status', '')
    if status in Reward.Status.values:
        items = items.filter(status=status)
    if 'export' in request.GET:
        return csv_file('winners', ['Phone', 'Mode', 'Amount', 'Status', 'Reference', 'Won', 'Note'], (
            [local_format(r.phone), r.mode_name, r.amount, r.get_status_display(), r.reference,
             r.created_at.strftime('%Y-%m-%d %H:%M'), r.detail] for r in items))
    return render(request, 'trivia/staff/winners.html', {
        'tab': 'winners', 'page': page_of(request, items), 'status': status,
        'statuses': Reward.Status.choices, 'credentials': has_credentials()})


@staff_only
@require_POST
def winner_update(request, pk):
    """Only rewards that failed or are uncertain can be changed by hand."""
    S = Reward.Status
    new = {'retry': S.PENDING, 'sent': S.PAID}.get(request.POST.get('action'))
    changed = new and Reward.objects.filter(pk=pk, status__in=[S.FAILED, S.REVIEW, S.SENDING]).update(
        status=new, detail='Set by %s' % request.user.username)
    if changed:
        messages.success(request, 'Airtime queued to send again.' if new == S.PENDING else 'Marked as sent.')
    else:
        messages.error(request, 'That reward has already moved on. Check its current status.')
    return redirect('staff_winners')


@staff_only
def settings_view(request):
    campaign = Campaign.current()
    data = (request.POST, request.FILES) if request.method == 'POST' else (None, None)
    form = CampaignForm(*data, instance=campaign)
    modes = GameModeFormSet(data[0], queryset=GameMode.objects.all(), prefix='modes')
    wards = WardFormSet(data[0], queryset=Ward.objects.all(), prefix='wards')
    if request.method == 'POST':
        if all([form.is_valid(), modes.is_valid(), wards.is_valid()]):
            form.save()
            modes.save()
            wards.save()
            messages.success(request, 'Settings saved.')
            return redirect('staff_settings')
        messages.error(request, 'Settings were not saved. Please check the highlighted fields.')
    return render(request, 'trivia/staff/settings.html', {
        'tab': 'settings', 'form': form, 'modes': modes, 'wards': wards, 'credentials': has_credentials()})
