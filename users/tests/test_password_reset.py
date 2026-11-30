import re
import threading
import time
from datetime import datetime, timedelta
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.cache import cache
from django.db import connection
from django.urls import reverse
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from users.models import RefreshTokenRevocation, User
from users.password_reset import password_reset_link, password_reset_token
from users.tests.errors import error, invalid_input
from users.verification import email_verification_token, encode_uid

Reason = RefreshTokenRevocation.Reason
PASSWORD = "Str0ng-pass!"
NEW_PASSWORD = "N3w-secret!"
REQUEST_URL = reverse("users:password-reset")
CONFIRM_URL = reverse("users:password-reset-confirm")
INVALID_LINK = error("invalid_link", "Посилання недійсне або застаріле")
REQUEST_ANSWER = {"message": "Якщо email зареєстровано, ми надіслали лист"}
PASSWORD_INVALID = (
    "password_invalid",
    "Пароль має містити 8–64 символи, щонайменше 1 велику літеру, 1 цифру, "
    "1 спеціальний символ і не містити пробілів",
)


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    # Request and login limits are stored in the cache: start with zero tries
    cache.clear()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        "ivan@mail.com", PASSWORD, first_name="Іван", email_verified=True
    )


def link_params(user):
    return {"uid": encode_uid(user), "token": password_reset_token.make_token(user)}


def token_made_ago(user, age):
    """A token as if the email was sent `age` ago."""
    with mock.patch.object(
        password_reset_token, "_now", return_value=datetime.now() - age
    ):
        return password_reset_token.make_token(user)


def confirm(client, params, password=NEW_PASSWORD, password_confirm=None):
    data = {
        **params,
        "password": password,
        "password_confirm": password if password_confirm is None else password_confirm,
    }
    return client.post(CONFIRM_URL, data, format="json")


def request_reset(client, email):
    return client.post(REQUEST_URL, {"email": email}, format="json")


def log_in(client, password, email="ivan@mail.com"):
    return client.post(
        reverse("users:login"), {"email": email, "password": password}, format="json"
    )


def params_from(email):
    link = re.search(r"https?://\S+", email.body).group()
    query = parse_qs(urlsplit(link).query)
    return {"uid": query["uid"][0], "token": query["token"][0]}


def reason_of(raw_token):
    jti = RefreshToken(raw_token, verify=False)["jti"]
    revocation = RefreshTokenRevocation.objects.filter(token__jti=jti).first()
    return revocation.reason if revocation else None


def password_unchanged(user):
    user.refresh_from_db()
    return user.check_password(PASSWORD)


# --- the link in the email ---


def test_link_leads_to_frontend_reset_page(user, settings):
    settings.FRONTEND_URL = "http://13.48.43.57/"  # trailing "/" is not doubled

    link = urlsplit(password_reset_link(user))

    assert f"{link.scheme}://{link.netloc}{link.path}" == (
        "http://13.48.43.57/reset-password"
    )
    assert set(parse_qs(link.query)) == {"uid", "token"}


def test_whole_way_from_forgot_password_to_login(
    api_client, user, mailoutbox, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        response = request_reset(api_client, "  IVAN@Mail.com ")

    assert response.status_code == 200
    assert response.json() == REQUEST_ANSWER
    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == ["ivan@mail.com"]
    assert email.subject == "Відновлення пароля на RealRate"
    assert "1 годину" in email.body

    assert confirm(api_client, params_from(email)).status_code == 204
    assert log_in(api_client, NEW_PASSWORD).status_code == 200


# --- password-reset (request) ---


def test_unconfirmed_email_gets_the_link_too(
    api_client, user, mailoutbox, django_capture_on_commit_callbacks
):
    # Someone registered with this email: the owner takes the account back
    user.email_verified = False
    user.save()

    with django_capture_on_commit_callbacks(execute=True):
        request_reset(api_client, "ivan@mail.com")

    assert len(mailoutbox) == 1


def make_inactive(user):
    user.is_active = False
    user.save()


@pytest.mark.parametrize(
    ("email", "change_user"),
    [("nobody@mail.com", None), ("ivan@mail.com", make_inactive)],
    ids=["unknown-email", "deactivated"],
)
def test_request_answers_the_same_but_sends_nothing(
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
        response = request_reset(api_client, email)

    assert response.status_code == 200
    assert response.json() == REQUEST_ANSWER
    assert mailoutbox == []


@pytest.mark.parametrize(
    ("email", "code"),
    [("", "required"), (None, "required"), ("abc", "invalid")],
)
def test_request_rejects_bad_email(api_client, db, email, code):
    response = request_reset(api_client, email)

    assert response.status_code == 400
    assert response.json()["fields"]["email"][0]["code"] == code


def test_request_is_limited_to_5_per_hour(api_client, db):
    # Any emails count: one IP can't flood many mailboxes either
    for i in range(5):
        assert request_reset(api_client, f"user{i}@mail.com").status_code == 200

    response = request_reset(api_client, "other@mail.com")

    assert response.status_code == 429
    assert response.json()["code"] == "throttled"


def test_request_limit_is_separate_from_verification_resend(api_client, db):
    for i in range(5):
        api_client.post(
            reverse("users:verify-email-resend"),
            {"email": f"user{i}@mail.com"},
            format="json",
        )

    assert request_reset(api_client, "other@mail.com").status_code == 200


# --- password-reset/confirm ---


def test_reset_sets_new_password_and_confirms_email(api_client, user):
    user.email_verified = False
    user.save()

    response = confirm(api_client, link_params(user))

    assert response.status_code == 204
    assert response.content == b""
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert user.email_verified is True  # the link came to this email
    assert not OutstandingToken.objects.exists()  # not logged in
    assert log_in(api_client, PASSWORD).status_code == 401
    assert log_in(api_client, NEW_PASSWORD).status_code == 200


def test_reset_ends_all_sessions_of_this_user_only(api_client, user):
    laptop = str(RefreshToken.for_user(user))
    phone = str(RefreshToken.for_user(user))
    other = User.objects.create_user("olga@mail.com", PASSWORD, email_verified=True)
    other_token = str(RefreshToken.for_user(other))

    confirm(api_client, link_params(user))

    assert reason_of(laptop) == Reason.PASSWORD_RESET
    assert reason_of(phone) == Reason.PASSWORD_RESET
    assert reason_of(other_token) is None
    refresh_url = reverse("users:refresh")
    assert api_client.post(refresh_url, {"refresh": phone}).status_code == 401


def test_old_session_after_reset_does_not_end_new_ones(api_client, user):
    # An old device sends its token after the reset: just 401, not a theft
    old = str(RefreshToken.for_user(user))
    confirm(api_client, link_params(user))
    new = log_in(api_client, NEW_PASSWORD).json()["refresh"]
    refresh_url = reverse("users:refresh")

    assert api_client.post(refresh_url, {"refresh": old}).status_code == 401

    assert reason_of(new) is None
    assert api_client.post(refresh_url, {"refresh": new}).status_code == 200


def test_link_works_only_once(api_client, user):
    params = link_params(user)
    confirm(api_client, params)

    response = confirm(api_client, params, password="An0ther-pass!")

    assert response.status_code == 400
    assert response.json() == INVALID_LINK
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)


def test_link_works_for_almost_1_hour(api_client, user):
    params = {
        "uid": encode_uid(user),
        "token": token_made_ago(user, timedelta(minutes=59)),
    }

    assert confirm(api_client, params).status_code == 204


def test_link_expires_after_1_hour(api_client, user):
    params = {
        "uid": encode_uid(user),
        "token": token_made_ago(user, timedelta(hours=1, minutes=1)),
    }

    response = confirm(api_client, params)

    assert response.json() == INVALID_LINK
    assert password_unchanged(user)


def test_logging_in_breaks_earlier_links(api_client, user):
    # Django's token covers last_login: the user remembered the password
    params = link_params(user)
    log_in(api_client, PASSWORD)

    assert confirm(api_client, params).json() == INVALID_LINK


def other_user_uid(user):
    return encode_uid(User.objects.create_user("olga@mail.com", PASSWORD))


@pytest.mark.parametrize(
    "make_params",
    [
        lambda user: {**link_params(user), "token": link_params(user)["token"] + "a"},
        lambda user: {"uid": encode_uid(user), "token": "garbage"},
        # email verification token of the same user: another purpose
        lambda user: {
            "uid": encode_uid(user),
            "token": email_verification_token.make_token(user),
        },
        lambda user: {**link_params(user), "uid": other_user_uid(user)},
        lambda user: {**link_params(user), "uid": "!!!"},
        lambda user: {**link_params(user), "uid": urlsafe_base64_encode(b"999999")},
        lambda user: {**link_params(user), "uid": urlsafe_base64_encode(b"9" * 30)},
    ],
    ids=[
        "tampered-token",
        "garbage-token",
        "verification-token",
        "other-user",
        "garbage-uid",
        "no-such-user",
        "uid-too-big",
    ],
)
def test_bad_link_gets_one_error(api_client, user, make_params):
    response = confirm(api_client, make_params(user))

    assert response.status_code == 400
    assert response.json() == INVALID_LINK
    assert password_unchanged(user)


def test_deactivated_user_gets_same_error(api_client, user):
    params = link_params(user)
    make_inactive(user)

    assert confirm(api_client, params).json() == INVALID_LINK
    assert password_unchanged(user)


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        (
            {"password": "Str0ng pass!"},
            {"password": [PASSWORD_INVALID]},
        ),
        (
            {"password": "Password1!"},
            {"password": [("password_too_common", "Пароль занадто поширений.")]},
        ),
        (
            {"password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD + "?"},
            {"password_confirm": [("passwords_do_not_match", "Паролі не збігаються")]},
        ),
        (
            {"password": "", "password_confirm": ""},
            {
                "password": [("required", "Вкажіть пароль")],
                "password_confirm": [("required", "Підтвердьте пароль")],
            },
        ),
    ],
    ids=["rules", "too-common", "do-not-match", "missing"],
)
def test_reset_checks_new_password(api_client, user, data, errors):
    params = link_params(user)

    response = confirm(api_client, params, **data)

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)
    assert password_unchanged(user)
    # Nothing was used up: the link still works with a good password
    assert confirm(api_client, params).status_code == 204


def test_new_password_must_not_be_similar_to_users_email(api_client, db):
    user = User.objects.create_user("ivanenko@mail.com", PASSWORD)

    response = confirm(api_client, link_params(user), password="Ivanenko1!")

    assert response.json() == invalid_input(
        {"password": [("password_too_similar", "Пароль надто схожий на email.")]}
    )
    assert password_unchanged(user)


def test_bad_password_is_reported_before_bad_link(api_client, user):
    params = {"uid": encode_uid(user), "token": "garbage"}

    response = confirm(api_client, params, password="short")

    assert response.json() == invalid_input({"password": [PASSWORD_INVALID]})


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({"token": "x"}, {"uid": [("required", "Відсутній uid")]}),
        ({"uid": "x", "token": ""}, {"token": [("required", "Відсутній token")]}),
    ],
)
def test_confirm_requires_uid_and_token(api_client, db, data, errors):
    response = confirm(api_client, data)

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)


def test_confirm_works_with_broken_auth_header(api_client, user):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer broken.token")

    assert confirm(api_client, link_params(user)).status_code == 204


@pytest.mark.django_db(transaction=True)
def test_two_submits_at_once_change_password_once(monkeypatch):
    # Real race: two threads, two DB connections. A pause after the token
    # check widens the window: without the lock both would see the old
    # password hash, both tokens would match and both would succeed.
    user = User.objects.create_user("ivan@mail.com", PASSWORD)
    params = link_params(user)
    original = password_reset_token.check_token

    def slow_check_token(user, token):
        result = original(user, token)
        time.sleep(0.3)
        return result

    monkeypatch.setattr(password_reset_token, "check_token", slow_check_token)
    start = threading.Barrier(2)
    statuses = []

    def worker(password):
        try:
            start.wait()
            statuses.append(confirm(APIClient(), params, password=password).status_code)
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

    assert sorted(statuses) == [204, 400]
