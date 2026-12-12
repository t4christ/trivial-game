#!/bin/sh
set -e

echo Migrating Database Models
python manage.py migrate --noinput

# Start Gunicorn processes
echo Starting Gunicorn.
exec gunicorn quiz.wsgi:application \
    --bind 0.0.0.0:8009 \
    --workers 1
