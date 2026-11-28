# Load the Celery app together with Django, so tasks use our settings
from .celery import app as celery_app

__all__ = ("celery_app",)
