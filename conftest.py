import pytest

from config.celery import app as celery_app


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """Tests start without the establishments added by a data migration."""
    # Imported here: Django is not set up yet when this file is loaded
    from places.models import Establishment

    with django_db_blocker.unblock():
        Establishment.objects.all().delete()


@pytest.fixture(autouse=True)
def celery_runs_tasks_immediately():
    """Tests don't need Redis or a worker: .delay() runs the task right away.

    Retries also run right away, without the pauses. An error that is left
    after all retries is kept in the result: `send_email.delay(...).get()`
    raises it. (task_eager_propagates is NOT used: with it Celery raises
    Retry instead of running the retry.)
    """
    celery_app.conf.task_always_eager = True
    yield
    celery_app.conf.task_always_eager = False


@pytest.fixture(autouse=True)
def plain_static_storage(settings):
    """Tests must not depend on collectstatic having been run.

    The manifest storage fails on {% static %} (admin pages) when the
    manifest file is missing, e.g. in a fresh clone or in CI.
    """
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
