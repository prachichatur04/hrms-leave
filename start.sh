#!/usr/bin/env bash
# Render start: set up the database (it is reachable at runtime), then serve the app.
set -o errexit
python manage.py migrate --noinput
python manage.py seed_demo --if-empty
exec gunicorn config.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 2 --timeout 60
