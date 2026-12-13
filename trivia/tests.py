import io
import json
from datetime import timedelta
from unittest import mock

import openpyxl
import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import MyUser

from . import payouts
from .game import NOT_ELIGIBLE, choose_questions
from .models import Campaign, Game, GameMode, Player, Question, Reward, Ward, WhitelistedNumber
from .phones import normalise_phone

PHONE = '2348031234567'


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('load_starter_questions', stdout=io.StringIO())
        WhitelistedNumber.objects.create(phone=PHONE)
        cls.staff = MyUser.objects.create_superuser('boss', 'boss@example.com', 'pw')

    def register(self, **changes):
        data = {'phone': '0803 123 4567', 'ward': Ward.objects.first().pk, 'village': 'Ikot Ebo',
                'password': 'secret1', 'accept_terms': 'on'} | changes
        return self.client.post('/register/', {k: v for k, v in data.items() if v is not None}, follow=True)

    def play(self, mode='easy', right=True, count=None, late=False):
        started = self.client.post('/play/%s/start/' % mode)
        self.assertEqual(started.status_code, 200, started.content)
        game = Game.objects.get(pk=started.json()['game'])
        answers = [q.correct_letter if right else 'ABCD'[('ABCD'.index(q.correct_letter) + 1) % 4] for q in game.questions.all()]
        if late:
            Game.objects.filter(pk=game.pk).update(started_at=timezone.now() - timedelta(seconds=70))
        reply = self.submit(game, answers[:count])
        game.refresh_from_db()
        return game, self.client.get(reply.json()['result'])

    def submit(self, game, answers):
        return self.client.post('/game/%s/submit/' % game.pk, json.dumps({'answers': answers}), content_type='application/json')


class PhoneTest(TestCase):
    def test_formats(self):
        for raw in ['08031234567', '+234 803 123 4567', '2348031234567', '8031234567', '0803-123-4567', '8031234567.0']:
            self.assertEqual(normalise_phone(raw), PHONE, raw)
        for raw in ['', None, '12345', 'hello', '080312345678', '+1 202 555 0100']:
            self.assertIsNone(normalise_phone(raw), raw)


class RegistrationTest(Base):
    def test_success_message(self):
        self.assertContains(self.register(), 'You have successfully been registered! Please select Easy, Medium or Hard mode')
        player = Player.objects.get()
        self.assertEqual((player.user.phone_number, player.village), (PHONE, 'Ikot Ebo'))

    def test_number_not_on_the_list(self):
        self.assertContains(self.register(phone='08051234567'), NOT_ELIGIBLE)
        self.assertFalse(Player.objects.exists())

    def test_terms_ward_and_village_are_required(self):
        for missing in ['accept_terms', 'ward', 'village']:
            self.register(**{missing: None})
            self.assertFalse(Player.objects.exists(), missing)

    def test_number_registers_once(self):
        self.register()
        self.client.logout()
        self.assertContains(self.register(), 'already registered')

    def test_login_with_any_phone_format(self):
        self.register()
        self.client.logout()
        self.assertContains(self.client.post('/login/', {'username': '+2348031234567', 'password': 'secret1'}, follow=True), 'Select your mode')

    def test_login_does_not_redirect_off_site(self):
        self.register()
        self.client.logout()
        reply = self.client.post('/login/', {'username': PHONE, 'password': 'secret1', 'next': 'https://evil.example/'})
        self.assertRedirects(reply, '/')


class GameTest(Base):
    def setUp(self):
        self.register()

    def test_modes_match_the_brief(self):
        self.assertEqual([(m.name, m.question_count, m.seconds, m.reward) for m in GameMode.objects.all()],
                         [('Easy', 5, 60, 100), ('Medium', 10, 60, 500), ('Hard', 15, 60, 1000)])

    def test_answers_are_never_sent_to_the_player(self):
        data = self.client.post('/play/easy/start/').json()
        self.assertEqual(set(data), {'game', 'seconds', 'questions'})
        self.assertEqual(set(data['questions'][0]), {'text', 'options'})
        self.assertEqual(list(data['questions'][0]['options']), ['A', 'B', 'C', 'D'])

    def test_original_soundtrack_until_a_song_is_uploaded(self):
        self.assertContains(self.client.get('/play/easy/'), 'audio/tapsound.mp3')
        Campaign.objects.update(song='campaign/ours.mp3')
        page = self.client.get('/play/easy/')
        self.assertContains(page, 'campaign/ours.mp3')
        self.assertNotContains(page, 'tapsound')

    def test_each_mode_wins_its_prize(self):
        for mode, name, amount in [('easy', 'Easy', '100'), ('medium', 'Medium', '500'), ('hard', 'Hard', '1,000')]:
            Reward.objects.all().delete()
            _, page = self.play(mode)
            self.assertContains(page, 'You earned N%s by completing the %s mode, your line will be credited shortly' % (amount, name))
            self.assertEqual(Reward.objects.get().amount, int(amount.replace(',', '')))

    def test_one_win_per_number(self):
        self.play('easy')
        game, page = self.play('hard')
        self.assertEqual(game.status, 'won')
        self.assertContains(page, 'No airtime this time')
        self.assertEqual(Reward.objects.get().amount, 100)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Reward.objects.create(phone=PHONE, mode_name='Easy', amount=100)

    def test_wrong_unfinished_or_late_games_do_not_win(self):
        for options, status in [({'right': False}, 'lost'), ({'count': 3}, 'timeout'), ({'late': True}, 'timeout')]:
            game, _ = self.play(**options)
            self.assertEqual(game.status, status)
        self.assertFalse(Reward.objects.exists())

    def test_answers_count_once(self):
        game, _ = self.play(right=False)
        self.submit(game, [q.correct_letter for q in game.questions.all()])
        game.refresh_from_db()
        self.assertEqual(game.status, 'lost')

    def test_malformed_answers(self):
        game = Game.objects.get(pk=self.client.post('/play/easy/start/').json()['game'])
        for body in ['', '[]', '{"answers": "ABCDA"}', 'null']:
            self.assertEqual(self.client.post('/game/%s/submit/' % game.pk, body, content_type='application/json').status_code, 400, body)
        self.assertEqual(self.submit(game, [{}, None, 5, 'Z', []]).status_code, 200)

    def test_removed_number_cannot_play(self):
        WhitelistedNumber.objects.all().delete()
        self.assertContains(self.client.get('/'), NOT_ELIGIBLE)
        self.assertEqual(self.client.post('/play/easy/start/').json()['error'], NOT_ELIGIBLE)

    def test_campaign_dates(self):
        now = timezone.now()
        Campaign.objects.update(ends_at=now - timedelta(days=1))
        self.assertIn('closed', self.client.post('/play/easy/start/').json()['error'])
        Campaign.objects.update(starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=2))
        self.assertIn('not opened', self.client.post('/play/easy/start/').json()['error'])

    def test_closes_on_2_february(self):
        self.assertEqual(timezone.localtime(Campaign.current().ends_at).strftime('%Y-%m-%d %H:%M'), '2027-02-02 23:59')

    def test_play_limit(self):
        Campaign.objects.update(games_per_3_hours=1)
        self.play(right=False)
        self.assertEqual(self.client.post('/play/easy/start/').status_code, 409)

    def test_mix_is_exact_and_prefers_unseen(self):
        mode = GameMode.objects.get(slug='medium')
        mode.easy_count, mode.medium_count, mode.hard_count = 3, 5, 2
        user = MyUser.objects.get(phone_number=PHONE)
        levels = [q.difficulty for q in choose_questions(user, mode)]
        self.assertEqual([levels.count(d) for d in ('easy', 'medium', 'hard')], [3, 5, 2])
        first, _ = self.play(right=False)
        second, _ = self.play(right=False)
        ids = lambda game: set(game.questions.values_list('question_id', flat=True))
        self.assertFalse(ids(first) & ids(second))  # 10 easy questions, 5 per game

    def test_too_few_questions(self):
        Question.objects.filter(difficulty='easy').update(is_active=False)
        self.assertEqual(self.client.post('/play/easy/start/').status_code, 409)

    def test_other_players_cannot_touch_a_game(self):
        game, _ = self.play(right=False)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/game/%s/' % game.pk).status_code, 404)
        self.assertEqual(self.submit(game, []).status_code, 404)

    def test_staff_preview_never_earns(self):
        self.client.force_login(self.staff)
        game, page = self.play()
        self.assertEqual(game.status, 'won')
        self.assertContains(page, 'staff preview')
        self.assertFalse(Reward.objects.exists())


@override_settings(ERC_USER='u', ERC_PASS='p', ERC_PRODUCT_ID='')
class PayoutTest(Base):
    def setUp(self):
        Campaign.current()
        Campaign.objects.update(payouts_enabled=True)
        self.reward = Reward.objects.create(phone=PHONE, mode_name='Easy', amount=100)

    def run_with(self, *posts, info=None):
        def reply(status, body):
            r = mock.Mock(status_code=status)
            r.json.side_effect = body if isinstance(body, Exception) else None
            r.json.return_value = body
            return r
        login = reply(200, {'token': 't'})
        info = info or {'products': [{'product_id': 'GLO-1', 'openRange': True}]}
        outcomes = [p if isinstance(p, Exception) else reply(*p) for p in posts]
        with mock.patch('requests.Session.post', side_effect=[login] + outcomes) as post, \
                mock.patch('requests.Session.get', return_value=reply(200, info)):
            payouts.pay_pending()
        self.reward.refresh_from_db()
        return post

    def test_paid_once_with_the_right_product(self):
        post = self.run_with((200, {'status': 201, 'reference': 'abc'}))
        self.assertEqual((self.reward.status, self.reward.reference), ('paid', 'abc'))
        self.assertEqual(post.call_args.kwargs['data']['product_id'], 'GLO-1')
        self.assertEqual(post.call_args.kwargs['data']['denomination'], 100)
        self.assertEqual(self.run_with().call_count, 0)

    def test_uncertain_outcomes_are_never_retried(self):
        for outcome in [requests.Timeout(), (502, ValueError()), (200, {'status': 500})]:
            Reward.objects.update(status='pending')
            with self.assertLogs('trivia.payouts', 'ERROR'):
                self.run_with(outcome)
            self.assertEqual(self.reward.status, 'review')
            self.assertEqual(self.run_with().call_count, 0)

    def test_refusal_fails(self):
        self.run_with((400, {'status': 402, 'message': 'Low balance'}))
        self.assertEqual((self.reward.status, self.reward.detail), ('failed', 'Low balance'))

    def test_login_problem_waits(self):
        with mock.patch('requests.Session.post', side_effect=requests.ConnectionError()):
            payouts.pay_pending()
        self.reward.refresh_from_db()
        self.assertEqual(self.reward.status, 'pending')

    def test_nothing_is_sent_while_off(self):
        Campaign.objects.update(payouts_enabled=False)
        self.assertEqual(self.run_with().call_count, 0)
        Campaign.objects.update(payouts_enabled=True)
        with override_settings(ERC_USER=None):
            self.assertEqual(self.run_with().call_count, 0)


class StaffPortalTest(Base):
    pages = ['staff_dashboard', 'staff_questions', 'staff_question_add', 'staff_question_upload', 'staff_question_template',
             'staff_numbers', 'staff_players', 'staff_winners', 'staff_settings']

    def test_access(self):
        for name in self.pages:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)
        self.register()
        for name in self.pages:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)
        self.client.force_login(self.staff)
        for name in self.pages:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def upload(self, rows, **extra):
        book = openpyxl.Workbook()
        for row in rows:
            book.active.append(row)
        data = io.BytesIO()
        book.save(data)
        self.client.force_login(self.staff)
        return self.client.post('/staff/questions/upload/', {'file': SimpleUploadedFile('q.xlsx', data.getvalue())} | extra, follow=True)

    HEADER = ['Difficulty', 'Question', 'A', 'B', 'C', 'D', 'Answer']

    def test_upload_replaces_only_uploaded_difficulties(self):
        self.assertContains(self.upload([self.HEADER, ['easy', 'New?', 1, 2, 3, 4.0, 'b']], replace='on'), '1 questions added')
        question = Question.objects.get(is_active=True, difficulty='easy')
        self.assertEqual((question.text, question.option_d, question.answer), ('New?', '4', 'B'))
        self.assertTrue(Question.objects.filter(is_active=True, difficulty='hard').exists())

    def test_bad_rows_upload_nothing(self):
        before = Question.objects.count()
        page = self.upload([self.HEADER, ['easy', 'Good?', 'a', 'b', 'c', 'd', 'A'], ['easy', 'Same?', 'x', 'x', 'c', 'd', 'A'], ['wild', 'Q', 'a', 'b', 'c', '', 'E']])
        self.assertContains(page, 'Row 3')
        self.assertContains(page, 'Row 4')
        self.assertEqual(Question.objects.count(), before)

    def test_numbers(self):
        self.client.force_login(self.staff)
        page = self.client.post('/staff/numbers/', {'numbers': '08051234567, 08031234567\nrubbish'}, follow=True)
        self.assertContains(page, '1 numbers added. 1 were already on the list.')
        self.assertContains(page, 'rubbish')
        self.assertContains(self.client.get('/staff/numbers/?q=0805'), '2348051234567')

    def test_winner_actions(self):
        self.client.force_login(self.staff)
        reward = Reward.objects.create(phone=PHONE, mode_name='Easy', amount=100, status='paid')
        url = reverse('staff_winner_update', args=[reward.pk])
        self.client.post(url, {'action': 'retry'})
        reward.refresh_from_db()
        self.assertEqual(reward.status, 'paid')  # sent airtime can never be queued again
        Reward.objects.update(status='failed')
        self.client.post(url, {'action': 'retry'})
        reward.refresh_from_db()
        self.assertEqual(reward.status, 'pending')

    def test_settings_save(self):
        self.client.force_login(self.staff)
        page = self.client.get('/staff/settings/')
        data = {}
        for form in [page.context['form'], *page.context['modes'], *page.context['wards'], page.context['modes'].management_form, page.context['wards'].management_form]:
            for field in form:
                value = field.value()
                if hasattr(value, 'strftime'):
                    value = value.strftime('%Y-%m-%dT%H:%M')
                if value is not None and value is not False and field.name not in ('logo', 'song'):
                    data[field.html_name] = value
        data |= {'party_name': 'New Name', 'modes-0-reward': 150}
        self.assertContains(self.client.post('/staff/settings/', data, follow=True), 'Settings saved')
        self.assertEqual((Campaign.current().party_name, GameMode.objects.get(slug='easy').reward), ('New Name', 150))

    def test_exports_neutralise_formulas(self):
        self.register(village='=HYPERLINK("x")')
        self.client.force_login(self.staff)
        self.assertIn("'=HYPERLINK", self.client.get('/staff/players/?export=1').content.decode())


class OldGamesTest(Base):
    def test_old_routes_are_gone(self):
        self.client.force_login(self.staff)
        for url in ['/generate_excel/', '/generate_winners/', '/stats_excel/', '/qload/', '/qloads/', '/statistics/', '/invite/', '/tap_and_tap/boss/']:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertRedirects(self.client.get('/recharge/easy/boss/'), '/')

    def test_only_the_new_payout_job_is_scheduled(self):
        from django.conf import settings
        self.assertEqual([job['task'] for job in settings.CELERY_BEAT_SCHEDULE.values()], ['trivia.pay_rewards'])

    def test_account_without_details_is_asked_for_them(self):
        user = MyUser.objects.create_user('old', 'old@example.com', 'pw')
        self.client.force_login(user)
        self.assertRedirects(self.client.get('/'), '/complete-profile/')
