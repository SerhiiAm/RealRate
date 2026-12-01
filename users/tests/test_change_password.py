import threading
import time

import pytest
from django.core.cache import cache
from django.db import connection
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from users import services
from users.models import RefreshTokenRevocation, User
from users.tests.errors import error, invalid_input

Reason = RefreshTokenRevocation.Reason
PASSWORD = "Str0ng-pass!"
NEW_PASSWORD = "N3w-secret!"
URL = reverse("profile:change-password")
REFRESH_URL = reverse("users:refresh")
CURRENT_INVALID = ("invalid_current_password", "Поточний пароль неправильний")
PASSWORD_INVALID = (
    "password_invalid",
    "Пароль має містити 8–64 символи, щонайменше 1 велику літеру, 1 цифру, "
    "1 спеціальний символ і не містити пробілів",
)


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    # Request limits are stored in the cache: start with zero tries
    cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        "ivan@mail.com", PASSWORD, first_name="Іван", email_verified=True
    )


def client_of(user):
    """Logged in as `user` with a real access token."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


@pytest.fixture
def api_client(user):
    return client_of(user)


def change(client, current=PASSWORD, password=NEW_PASSWORD, password_confirm=None):
    data = {
        "current_password": current,
        "password": password,
        "password_confirm": password if password_confirm is None else password_confirm,
    }
    return client.post(URL, data, format="json")


def log_in(password):
    return APIClient().post(
        reverse("users:login"),
        {"email": "ivan@mail.com", "password": password},
        format="json",
    )


def refresh(raw_token):
    return APIClient().post(REFRESH_URL, {"refresh": raw_token}, format="json")


def reason_of(raw_token):
    jti = RefreshToken(raw_token, verify=False)["jti"]
    revocation = RefreshTokenRevocation.objects.filter(token__jti=jti).first()
    return revocation.reason if revocation else None


def password_unchanged(user):
    user.refresh_from_db()
    return user.check_password(PASSWORD)


# --- success ---


def test_change_sets_new_password_and_keeps_this_device_logged_in(api_client, user):
    response = change(api_client)

    assert response.status_code == 200
    tokens = response.json()
    assert set(tokens) == {"access", "refresh"}
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert log_in(PASSWORD).status_code == 401
    assert log_in(NEW_PASSWORD).status_code == 200
    # The new pair works: this device stays logged in
    me = APIClient()
    me.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert me.get(reverse("profile:me")).status_code == 200
    assert refresh(tokens["refresh"]).status_code == 200


def test_change_logs_out_other_devices_of_this_user_only(api_client, user):
    laptop = str(RefreshToken.for_user(user))
    phone = str(RefreshToken.for_user(user))
    other = User.objects.create_user("olga@mail.com", PASSWORD, email_verified=True)
    other_token = str(RefreshToken.for_user(other))

    new = change(api_client).json()["refresh"]

    assert reason_of(laptop) == Reason.PASSWORD_CHANGED
    assert reason_of(phone) == Reason.PASSWORD_CHANGED
    assert reason_of(new) is None
    assert reason_of(other_token) is None
    assert refresh(phone).status_code == 401


def test_old_device_after_change_is_not_a_theft(api_client, user):
    # An old device sends its token after the change: just 401, the new
    # session of this device is not ended
    old = str(RefreshToken.for_user(user))
    new = change(api_client).json()["refresh"]

    assert refresh(old).status_code == 401

    assert reason_of(new) is None
    assert refresh(new).status_code == 200


# --- email "your password was changed" ---


def test_change_sends_notice_with_forgot_password_link(
    api_client, settings, mailoutbox, django_capture_on_commit_callbacks
):
    settings.FRONTEND_URL = "http://13.48.43.57/"  # trailing "/" is not doubled

    with django_capture_on_commit_callbacks(execute=True):
        change(api_client)

    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == ["ivan@mail.com"]
    assert email.subject == "Пароль на RealRate змінено"
    # A plain page link, no reset token: it must not expire
    assert email.body == (
        "Вітаємо!\n\n"
        "Пароль вашого акаунта на RealRate щойно змінено.\n\n"
        "Якщо це були ви, нічого робити не потрібно.\n\n"
        "Якщо ви не змінювали пароль, хтось інший має доступ до вашого акаунта.\n"
        "Відновіть пароль за посиланням — після цього всі пристрої буде "
        "розлогінено:\n"
        "http://13.48.43.57/forgot-password"
    )


def test_failed_change_sends_no_email(
    api_client, mailoutbox, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        change(api_client, current="Wr0ng-pass!")

    assert mailoutbox == []


def test_no_email_if_change_is_rolled_back(
    api_client, user, monkeypatch, mailoutbox, django_capture_on_commit_callbacks
):
    # Something fails after the email was queued: nothing is saved, so the
    # owner must not be told that the password was changed
    def broken_log_in(user):
        raise RuntimeError("token error")

    monkeypatch.setattr(services, "log_in", broken_log_in)

    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError):
            change(api_client)

    assert mailoutbox == []
    assert password_unchanged(user)


# --- errors ---


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        (
            {"current": "", "password": "", "password_confirm": ""},
            {
                "current_password": [("required", "Вкажіть поточний пароль")],
                "password": [("required", "Вкажіть пароль")],
                "password_confirm": [("required", "Підтвердьте пароль")],
            },
        ),
        ({"current": "Wr0ng-pass!"}, {"current_password": [CURRENT_INVALID]}),
        # not trimmed: the current password with a space is a wrong one
        ({"current": PASSWORD + " "}, {"current_password": [CURRENT_INVALID]}),
        ({"password": "Str0ng pass!"}, {"password": [PASSWORD_INVALID]}),
        (
            {"password": "Password123!"},
            {"password": [("password_too_common", "Пароль занадто поширений.")]},
        ),
        (
            {"password": "Ivan@mail.co1"},
            {"password": [("password_too_similar", "Пароль надто схожий на email.")]},
        ),
        (
            {"password_confirm": NEW_PASSWORD + "?"},
            {"password_confirm": [("passwords_do_not_match", "Паролі не збігаються")]},
        ),
        (
            {"password": PASSWORD},
            {
                "password": [
                    (
                        "password_same_as_current",
                        "Новий пароль має відрізнятися від поточного",
                    )
                ]
            },
        ),
        # wrong current password and a bad new one: both errors at once
        (
            {"current": "Wr0ng-pass!", "password": "short"},
            {"current_password": [CURRENT_INVALID], "password": [PASSWORD_INVALID]},
        ),
    ],
    ids=[
        "missing",
        "wrong-current",
        "current-not-trimmed",
        "rules",
        "too-common",
        "similar-to-email",
        "do-not-match",
        "same-as-current",
        "all-at-once",
    ],
)
def test_change_rejects_and_keeps_everything(api_client, user, data, errors):
    session = str(RefreshToken.for_user(user))

    response = change(api_client, **data)

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)
    assert password_unchanged(user)
    assert reason_of(session) is None  # nobody was logged out


def test_requires_access_token(user):
    response = change(APIClient())

    assert response.status_code == 401
    assert response.json() == error("not_authenticated", "Потрібно увійти в акаунт")
    assert password_unchanged(user)


def test_limited_to_10_per_hour_per_user(api_client, user):
    for _ in range(10):
        assert change(api_client, current="Wr0ng-pass!").status_code == 400

    response = change(api_client)

    assert response.status_code == 429
    assert response.json()["code"] == "throttled"
    assert password_unchanged(user)
    # Another user is not limited
    other = User.objects.create_user("olga@mail.com", PASSWORD, email_verified=True)
    assert change(client_of(other)).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_two_submits_at_once_change_password_once(monkeypatch):
    # Real race: two threads, two DB connections, two different new
    # passwords (two tabs). A pause after each password check widens the
    # window: without the lock and the second check both would succeed.
    user = User.objects.create_user("ivan@mail.com", PASSWORD, email_verified=True)
    original = User.check_password

    def slow_check_password(self, raw_password):
        result = original(self, raw_password)
        time.sleep(0.3)
        return result

    monkeypatch.setattr(User, "check_password", slow_check_password)
    start = threading.Barrier(2)
    statuses = []

    def worker(password):
        try:
            client = client_of(user)
            start.wait()
            statuses.append(change(client, password=password).status_code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=worker, args=(password,))
        for password in (NEW_PASSWORD, "An0ther-pass!")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(statuses) == [200, 400]
