#!/usr/bin/env bash
# Render build: install, collect static, migrate, seed demo data on an empty database.
set -o errexit
pip install --upgrade pip
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed_demo --if-empty
