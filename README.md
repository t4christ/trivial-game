# Free Airtime Trivia

A timed multiple-choice trivia about Etinan State Constituency. Approved phone numbers can
earn airtime once by completing Easy, Medium or Hard mode.

## Run it locally

    python3 -m venv env && env/bin/pip install -r requirements.txt
    export DEBUG=True SQLITE_PATH=$PWD/var/local.sqlite3 && mkdir -p var
    env/bin/python manage.py migrate
    env/bin/python manage.py load_starter_questions
    env/bin/python manage.py createsuperuser
    env/bin/python manage.py runserver 127.0.0.1:8010

Staff portal: `/staff/` (questions, approved numbers, players, winners, settings).
Tests: `env/bin/python manage.py test trivia` and `manage.py test accounts.tests`.

## Where things are

- `trivia/game.py`: who can play, how questions are drawn, how a game is marked
- `trivia/payouts.py`: sending airtime through Prime Airtime (ERC)
- `recharge/`, `taptap/`, `erc/`: the previous games. Their data is kept, but their pages are no longer served.

## Going live

1. Set `SECRET_KEY`, `ERC_USER`, `ERC_PASS`, and the database, Redis and S3 settings. `start.sh` runs migrations.
2. Run `python manage.py collectstatic` so the new styles reach S3.
3. Check the airtime account with one real top-up: `python manage.py test_airtime 0803... --amount 50 --confirm`
4. Add approved numbers and questions in the portal, then turn on "Send airtime" in Settings.
   The Celery worker and beat must be running for airtime to be sent.
