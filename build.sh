#!/usr/bin/env bash
# Render build: install dependencies and collect static files (no database access needed).
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
