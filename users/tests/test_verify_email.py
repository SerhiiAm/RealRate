import re
import threading
import time
from datetime import datetime, timedelta
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.db import connection
from django.urls import reverse
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import AccessToken

from users.models import User
from users.tests.errors import error, invalid_input
from users.verification import (
    email_verification_token,
    encode_uid,
    verification_link,
)

PASSWORD = "Str0ng-pass!"
VERIFY_URL = reverse("users:verify-email")
RESEND_URL = reverse("users:verify-email-resend")
INVALID_LINK = error("invalid_link", "Посилання недійсне або застаріле")
RESEND_ANSWER = {"message": "Якщо email зареєстровано, ми надіслали лист"}


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    # The resend limit is stored in the cache: start every test with zero tries
    cache.clear()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        "ivan@mail.com", PASSWORD, first_name="Іван", last_name="Шевченко"
    )


def link_params(user):
    return {"uid": encode_uid(user), "token": email_verification_token.make_token(user)}


def token_made_ago(user, age):
    """A token as if the email was sent `age` ago."""
    with mock.patch.object(
        email_verification_token, "_now", return_value=datetime.now() - age
    ):
        return email_verification_token.make_token(user)


def verify(client, params):
    return client.post(VERIFY_URL, params, format="json")


def link_from(email):
    return re.search(r"https?://\S+", email.body).group()


# --- the link in the email ---


def test_link_leads_to_frontend_page_with_uid_and_token(user, settings):
    settings.FRONTEND_URL = "http://13.48.43.57"

    link = urlsplit(verification_link(user))

    assert f"{link.scheme}://{link.netloc}{link.path}" == (
        "http://13.48.43.57/verify-email"
    )
    assert set(parse_qs(link.query)) == {"uid", "token"}


def test_link_has_no_double_slash_when_frontend_url_ends_with_slash(user, settings):
    settings.FRONTEND_URL = "http://13.48.43.57/"

    assert verification_link(user).startswith("http://13.48.43.57/verify-email?")


def test_link_from_registration_email_confirms_and_logs_in(
    api_client, db, mailoutbox, django_capture_on_commit_callbacks
):
    # The whole way: register -> email -> the frontend sends uid and token
    with django_capture_on_commit_callbacks(execute=True):
        api_client.post(
            reverse("users:register"),
            {
                "email": "olga@mail.com",
                "first_name": "Ольга",
                "password": PASSWORD,
                "password_confirm": PASSWORD,
            },
            format="json",
        )
    email = mailoutbox[0]
    query = parse_qs(urlsplit(link_from(email)).query)

    response = verify(api_client, {"uid": query["uid"][0], "token": query["token"][0]})

    assert response.status_code == 200
    assert email.subject == "Підтвердіть email на RealRate"
    assert "24 години" in email.body


# --- verify-email ---


def test_verify_confirms_email_and_logs_in(api_client, user):
    response = verify(api_client, link_params(user))

    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {
        "id": user.id,
        "email": "ivan@mail.com",
        "first_name": "Іван",
        "last_name": "Шевченко",
        "role": "user",
        "photo": None,
    }
    assert set(body) == {"user", "access", "refresh"}
    assert str(AccessToken(body["access"])["user_id"]) == str(user.id)
    assert OutstandingToken.objects.filter(user=user).count() == 1  # for blacklist
    user.refresh_from_db()
    assert user.email_verified is True
    assert user.last_login is not None  # analytics: the first login


def test_user_can_log_in_after_verification(api_client, user):
    verify(api_client, link_params(user))

    response = api_client.post(
        reverse("users:login"),
        {"email": "ivan@mail.com", "password": PASSWORD},
        format="json",
    )

    assert response.status_code == 200


def test_link_works_only_once(api_client, user):
    params = link_params(user)
    verify(api_client, params)

    response = verify(api_client, params)

    assert response.status_code == 400
    assert response.json() == INVALID_LINK
    assert OutstandingToken.objects.count() == 1  # no second pair


def test_link_works_for_almost_24_hours(api_client, user):
    params = {
        "uid": encode_uid(user),
        "token": token_made_ago(user, timedelta(hours=23, minutes=59)),
    }

    assert verify(api_client, params).status_code == 200


def test_link_expires_after_24_hours(api_client, user):
    params = {
        "uid": encode_uid(user),
        "token": token_made_ago(user, timedelta(hours=24, minutes=1)),
    }

    response = verify(api_client, params)

    assert response.json() == INVALID_LINK
    user.refresh_from_db()
    assert user.email_verified is False


def test_link_survives_secret_key_change(api_client, user, settings):
    # The old key is kept in SECRET_KEY_FALLBACKS while links sent with it live
    settings.SECRET_KEY = "old-key-" + "x" * 50
    params = link_params(user)
    settings.SECRET_KEY_FALLBACKS = [settings.SECRET_KEY]
    settings.SECRET_KEY = "new-key-" + "y" * 50

    assert verify(api_client, params).status_code == 200


def test_logging_in_does_not_break_the_link(api_client, user, settings):
    # With the check off on the server users log in before clicking the link
    settings.EMAIL_VERIFICATION_REQUIRED = False
    params = link_params(user)
    api_client.post(
        reverse("users:login"),
        {"email": "ivan@mail.com", "password": PASSWORD},
        format="json",
    )

    assert verify(api_client, params).status_code == 200


def other_user_uid(user):
    other = User.objects.create_user("olga@mail.com", PASSWORD)
    return encode_uid(other)


@pytest.mark.parametrize(
    "make_params",
    [
        # token changed by hand
        lambda user: {**link_params(user), "token": link_params(user)["token"] + "a"},
        lambda user: {"uid": encode_uid(user), "token": "garbage"},
        lambda user: {"uid": encode_uid(user), "token": "zzzzzzzzzzzzzz-abc"},
        # password reset token of the same user: another purpose
        lambda user: {
            "uid": encode_uid(user),
            "token": default_token_generator.make_token(user),
        },
        # a valid token, but for another user
        lambda user: {**link_params(user), "uid": other_user_uid(user)},
        # uid: garbage, not a number, no such user, too big for the database
        lambda user: {**link_params(user), "uid": "!!!"},
        lambda user: {**link_params(user), "uid": urlsafe_base64_encode(b"abc")},
        lambda user: {**link_params(user), "uid": urlsafe_base64_encode(b"999999")},
        lambda user: {**link_params(user), "uid": urlsafe_base64_encode(b"9" * 30)},
        lambda user: {**link_params(user), "uid": urlsafe_base64_encode(b"\xff")},
    ],
    ids=[
        "tampered-token",
        "garbage-token",
        "huge-timestamp",
        "reset-token",
        "other-user",
        "garbage-uid",
        "uid-not-number",
        "no-such-user",
        "uid-too-big",
        "uid-not-text",
    ],
)
def test_bad_link_gets_one_error(api_client, user, make_params):
    response = verify(api_client, make_params(user))

    assert response.status_code == 400
    assert response.json() == INVALID_LINK
    assert not User.objects.filter(email_verified=True).exists()
    assert not OutstandingToken.objects.exists()


def test_link_stops_working_when_email_changes(api_client, user):
    params = link_params(user)
    user.email = "new@mail.com"
    user.save()

    assert verify(api_client, params).json() == INVALID_LINK


def test_deactivated_user_gets_same_error(api_client, user):
    params = link_params(user)
    user.is_active = False
    user.save()

    response = verify(api_client, params)

    assert response.json() == INVALID_LINK
    user.refresh_from_db()
    assert user.email_verified is False


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({"token": "x"}, {"uid": [("required", "Відсутній uid")]}),
        ({"uid": "x", "token": ""}, {"token": [("required", "Відсутній token")]}),
        (
            {},
            {
                "uid": [("required", "Відсутній uid")],
                "token": [("required", "Відсутній token")],
            },
        ),
    ],
)
def test_verify_requires_uid_and_token(api_client, db, data, errors):
    response = verify(api_client, data)

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)


def test_verify_works_with_broken_auth_header(api_client, user):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer broken.token")

    assert verify(api_client, link_params(user)).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_two_clicks_at_once_give_one_login(monkeypatch):
    # Real race: two threads, two DB connections. A pause after the token
    # check widens the window: without the lock both would see "not verified
    # yet" and both get a token pair.
    user = User.objects.create_user("ivan@mail.com", PASSWORD)
    params = link_params(user)
    original = email_verification_token.check_token

    def slow_check_token(user, token):
        result = original(user, token)
        time.sleep(0.3)
        return result

    monkeypatch.setattr(email_verification_token, "check_token", slow_check_token)
    start = threading.Barrier(2)
    statuses = []

    def worker():
        try:
            start.wait()
            statuses.append(verify(APIClient(), params).status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(statuses) == [200, 400]
    assert OutstandingToken.objects.filter(user=user).count() == 1


# --- verify-email/resend ---


def resend(client, email, **extra):
    return client.post(RESEND_URL, {"email": email}, format="json", **extra)


def test_resend_sends_new_working_link(
    api_client, user, mailoutbox, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        response = resend(api_client, "  IVAN@Mail.com ")

    assert response.status_code == 200
    assert response.json() == RESEND_ANSWER
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["ivan@mail.com"]
    query = parse_qs(urlsplit(link_from(mailoutbox[0])).query)
    params = {"uid": query["uid"][0], "token": query["token"][0]}
    assert verify(api_client, params).status_code == 200


def test_old_link_still_works_after_resend(
    api_client, user, django_capture_on_commit_callbacks
):
    old_params = {
        "uid": encode_uid(user),
        "token": token_made_ago(user, timedelta(hours=1)),
    }
    with django_capture_on_commit_callbacks(execute=True):
        resend(api_client, "ivan@mail.com")

    assert verify(api_client, old_params).status_code == 200


def make_verified(user):
    user.email_verified = True
    user.save()


def make_inactive(user):
    user.is_active = False
    user.save()


@pytest.mark.parametrize(
    ("email", "change_user"),
    [
        ("nobody@mail.com", None),
        ("ivan@mail.com", make_verified),
        ("ivan@mail.com", make_inactive),
    ],
    ids=["unknown-email", "already-verified", "deactivated"],
)
def test_resend_answers_the_same_but_sends_nothing(
    api_client,
    user,
    mailoutbox,
    django_capture_on_commit_callbacks,
    email,
    change_user,
):
    if change_user:
        change_user(user)

    with django_capture_on_commit_callbacks(execute=True):
        response = resend(api_client, email)

    assert response.status_code == 200
    assert response.json() == RESEND_ANSWER
    assert mailoutbox == []


@pytest.mark.parametrize(
    ("email", "code"),
    [("", "required"), (None, "required"), ("abc", "invalid")],
)
def test_resend_rejects_bad_email(api_client, db, email, code):
    response = resend(api_client, email)

    assert response.status_code == 400
    assert response.json()["fields"]["email"][0]["code"] == code


def test_resend_is_limited_to_5_per_hour(api_client, db):
    # Any emails count: one IP can't flood many mailboxes either
    for i in range(5):
        assert resend(api_client, f"user{i}@mail.com").status_code == 200

    response = resend(api_client, "other@mail.com")

    assert response.status_code == 429
    assert response.json()["code"] == "throttled"
