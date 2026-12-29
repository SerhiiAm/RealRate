from datetime import timedelta

import pytest
from axes.models import AccessAttempt
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from rest_framework.test import APIClient

from users.models import User
from users.tests.errors import error

PASSWORD = "Str0ng-pass!"
URL = reverse("admin:login")
API_URL = reverse("users:login")
LOCKED_MESSAGE = "Забагато спроб входу. Спробуйте через 15 хвилин"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    # The API login limit is stored in the cache
    cache.clear()


@pytest.fixture(autouse=True)
def admin():
    return User.objects.create_superuser("admin@mail.com", PASSWORD)


def log_in(password=PASSWORD, email="admin@mail.com", ip="1.1.1.1", **headers):
    """Send the admin login form from a new browser."""
    return Client(REMOTE_ADDR=ip).post(
        URL, {"username": email, "password": password}, headers=headers
    )


def fail(times, **kwargs):
    for _ in range(times):
        response = log_in(password="Wrong-pass1!", **kwargs)
    return response


def api_log_in(password):
    data = {"email": "admin@mail.com", "password": password}
    return APIClient(REMOTE_ADDR="1.1.1.1").post(API_URL, data, format="json")


def is_logged_in(response):
    return response.status_code == 302 and "sessionid" in response.cookies


def move_attempts_back(minutes):
    for attempt in AccessAttempt.objects.all():
        attempt.attempt_time -= timedelta(minutes=minutes)
        attempt.save()


def test_four_failures_do_not_lock():
    response = fail(4)

    assert response.status_code == 200  # the form with an error
    assert is_logged_in(log_in())


def test_fifth_failure_locks_even_the_right_password():
    response = fail(5)

    assert response.status_code == 429
    assert response.content.decode() == LOCKED_MESSAGE

    response = log_in()

    assert response.status_code == 429
    assert not is_logged_in(response)


def test_failures_with_different_emails_are_counted_together():
    for number in range(5):
        fail(1, email=f"admin{number}@mail.com")

    assert log_in().status_code == 429


def test_other_ip_is_not_locked():
    fail(5)

    assert is_logged_in(log_in(ip="2.2.2.2"))


def test_lock_ends_after_15_minutes():
    fail(5)

    move_attempts_back(minutes=14)
    assert log_in().status_code == 429

    move_attempts_back(minutes=1)
    assert is_logged_in(log_in())


def test_trying_while_locked_does_not_make_the_lock_longer():
    fail(5)
    move_attempts_back(minutes=14)

    fail(1)

    move_attempts_back(minutes=1)
    assert is_logged_in(log_in())


def test_successful_login_resets_the_counter():
    fail(4)
    log_in()

    fail(4)

    assert is_logged_in(log_in())


def test_fake_forwarded_header_does_not_help():
    # No proxy (NUM_PROXIES=0): the header comes from the client itself
    for number in range(5):
        fail(1, **{"X-Forwarded-For": f"9.9.9.{number}"})

    assert log_in().status_code == 429


def test_behind_nginx_only_the_visitor_is_locked(settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    nginx = "172.18.0.1"
    # Nginx adds the real address at the end; the first one is a fake
    fail(5, ip=nginx, **{"X-Forwarded-For": "9.9.9.9, 3.3.3.3"})

    attacker = log_in(ip=nginx, **{"X-Forwarded-For": "3.3.3.3"})
    other_admin = log_in(ip=nginx, **{"X-Forwarded-For": "4.4.4.4"})

    assert attacker.status_code == 429
    assert is_logged_in(other_admin)


def test_failed_api_logins_do_not_lock_the_admin_panel():
    responses = [api_log_in("Wrong-pass1!") for _ in range(6)]

    # Our usual error every time, not the lockout page
    assert all(response.status_code == 401 for response in responses)
    assert responses[-1].json() == error(
        "invalid_credentials", "Неправильний email або пароль"
    )
    assert is_logged_in(log_in())


def test_locked_admin_panel_does_not_block_api_login():
    fail(5)

    assert api_log_in(PASSWORD).status_code == 200


def test_password_is_not_stored():
    fail(2)

    attempt = AccessAttempt.objects.get()
    assert "Wrong-pass1!" not in attempt.post_data
