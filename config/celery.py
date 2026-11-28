"""Celery app: runs slow jobs (sending emails) outside the HTTP request.

The web container puts a job into Redis, the worker container takes it
from there and runs it. Start the worker: `celery -A config worker`.
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("config")
# All Celery settings live in Django settings with the CELERY_ prefix
app.config_from_object("django.conf:settings", namespace="CELERY")
# Finds tasks.py in every installed app (e.g. users/tasks.py)
app.autodiscover_tasks()
