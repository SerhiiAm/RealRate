import threading
import time
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from users import services, tokens
from users.models import RefreshTokenRevocation, User
from users.tests.errors import error, invalid_input

Reason = RefreshTokenRevocation.Reason
PASSWORD = "Str0ng-pass!"
URL = reverse("users:refresh")
INVALID = error("invalid_refresh_token", "Refresh-токен недійсний або прострочений")


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user("ivan@mail.com", PASSWORD, email_verified=True)


def new_refresh(user):
    """A refresh token as login would issue it (recorded in OutstandingToken)."""
    return str(RefreshToken.for_user(user))


def reason_of(raw_token):
    jti = RefreshToken(raw_token, verify=False)["jti"]
    revocation = RefreshTokenRevocation.objects.filter(token__jti=jti).first()
    return revocation.reason if revocation else None


def is_blacklisted(raw_token):
    # So simplejwt's own tools (admin, check_blacklist) also see it as revoked
    jti = RefreshToken(raw_token, verify=False)["jti"]
    return BlacklistedToken.objects.filter(token__jti=jti).exists()


def post_refresh(client, raw_token):
    return client.post(URL, {"refresh": raw_token}, format="json")


@pytest.mark.django_db
def test_refresh_returns_new_pair_and_revokes_old(api_client, user):
    old = new_refresh(user)

    response = post_refresh(api_client, old)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access", "refresh"}
    assert body["refresh"] != old
    assert str(AccessToken(body["access"])["user_id"]) == str(user.id)
    assert reason_of(old) == Reason.ROTATED
    assert reason_of(body["refresh"]) is None


@pytest.mark.django_db
def test_new_refresh_token_can_be_refreshed_again(api_client, user):
    first = post_refresh(api_client, new_refresh(user)).json()["refresh"]

    response = post_refresh(api_client, first)

    assert response.status_code == 200


def refresh_of_session(user, login_age):
    """A refresh token of a session that was already refreshed before."""
    token = RefreshToken.for_user(user)
    token["login_at"] = token["iat"] - int(login_age.total_seconds())
    return token


def exchange(client, raw_token):
    return RefreshToken(post_refresh(client, raw_token).json()["refresh"])


def lifetime(token):
    return timedelta(seconds=token["exp"] - token["iat"])


@pytest.mark.django_db
def test_login_time_is_kept_through_refreshes(api_client, user):
    first = RefreshToken.for_user(user)
    first["iat"] -= 24 * 60 * 60  # logged in a day ago

    second = exchange(api_client, str(first))
    third = exchange(api_client, str(second))

    assert second["login_at"] == first["iat"]
    assert third["login_at"] == first["iat"]


@pytest.mark.django_db
def test_refresh_token_lives_3_days_while_session_is_young(api_client, user):
    old = refresh_of_session(user, timedelta(days=10))

    new = exchange(api_client, str(old))

    # iat and exp are set one after another: they may differ by a second
    assert abs(lifetime(new) - timedelta(days=3)) <= timedelta(seconds=1)


@pytest.mark.django_db
def test_refresh_token_does_not_outlive_14_days_after_login(api_client, user):
    old = refresh_of_session(user, timedelta(days=13))

    new = exchange(api_client, str(old))

    assert new["exp"] == old["login_at"] + 14 * 24 * 60 * 60


@pytest.mark.django_db
def test_new_login_starts_new_14_days(api_client, user):
    refresh_of_session(user, timedelta(days=13))  # an old session of the user
    login = RefreshToken(services.log_in(user)["refresh"])

    new = exchange(api_client, str(login))

    assert new["login_at"] == login["iat"]


@pytest.mark.django_db
def test_reuse_of_rotated_token_ends_all_sessions(api_client, user):
    stolen = new_refresh(user)
    phone = new_refresh(user)  # another device of the same user
    other_user_token = new_refresh(User.objects.create_user("olga@mail.com", PASSWORD))
    owner_new = post_refresh(api_client, stolen).json()["refresh"]

    response = post_refresh(api_client, stolen)  # the thief uses it again

    assert response.status_code == 401
    assert response.json() == INVALID
    assert reason_of(owner_new) == Reason.REUSE_DETECTED
    assert reason_of(phone) == Reason.REUSE_DETECTED
    assert reason_of(stolen) == Reason.ROTATED  # keeps its original reason
    assert reason_of(other_user_token) is None  # other users are not touched
    assert is_blacklisted(owner_new) and is_blacklisted(phone)
    assert not is_blacklisted(other_user_token)
    assert post_refresh(api_client, owner_new).status_code == 401


@pytest.mark.django_db
def test_ending_all_sessions_takes_same_queries_for_any_number_of_sessions():
    # No query per session (N+1): a user with many devices costs the same
    def queries_to_end_sessions(email, sessions):
        owner = User.objects.create_user(email, PASSWORD)
        for _ in range(sessions):
            new_refresh(owner)
        with CaptureQueriesContext(connection) as queries:
            tokens.revoke_all_refresh_tokens(owner.id, Reason.REUSE_DETECTED)
        assert (
            RefreshTokenRevocation.objects.filter(
                token__user=owner, reason=Reason.REUSE_DETECTED
            ).count()
            == sessions
        )
        return len(queries)

    assert queries_to_end_sessions("a@mail.com", 2) == queries_to_end_sessions(
        "b@mail.com", 10
    )


@pytest.mark.django_db
def test_ending_all_sessions_when_a_token_is_already_blacklisted(user):
    # E.g. blacklisted by hand in simplejwt's admin: no revocation row yet
    raw = new_refresh(user)
    RefreshToken(raw).blacklist()

    tokens.revoke_all_refresh_tokens(user.id, Reason.REUSE_DETECTED)

    assert reason_of(raw) == Reason.REUSE_DETECTED


@pytest.mark.django_db
def test_reuse_after_logout_is_not_a_theft(api_client, user):
    logged_out = new_refresh(user)
    phone = new_refresh(user)
    api_client.post(reverse("users:logout"), {"refresh": logged_out}, format="json")

    response = post_refresh(api_client, logged_out)  # an old tab after logout

    assert response.status_code == 401
    assert reason_of(phone) is None  # other sessions stay
    assert post_refresh(api_client, phone).status_code == 200


@pytest.mark.django_db
def test_revoked_token_is_in_simplejwt_blacklist(api_client, user):
    old = new_refresh(user)

    post_refresh(api_client, old)

    assert is_blacklisted(old)


def expired_refresh(user):
    token = RefreshToken.for_user(user)
    token.set_exp(lifetime=-timedelta(seconds=1))
    return str(token)


def tampered_refresh(user):
    raw = new_refresh(user)
    return raw[:-2] + ("aa" if raw[-2:] != "aa" else "bb")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "make_token",
    [
        lambda user: "not-a-token",
        tampered_refresh,  # wrong signature
        expired_refresh,
        lambda user: str(RefreshToken.for_user(user).access_token),  # wrong type
    ],
    ids=["garbage", "tampered", "expired", "access-instead-of-refresh"],
)
def test_refresh_rejects_bad_tokens(api_client, user, make_token):
    response = post_refresh(api_client, make_token(user))

    assert response.status_code == 401
    assert response.json() == INVALID
    assert response.headers["WWW-Authenticate"] == 'Bearer realm="api"'
    assert not RefreshTokenRevocation.objects.exists()


@pytest.mark.django_db
def test_refresh_rejects_token_unknown_to_database(api_client, user):
    raw = new_refresh(user)
    OutstandingToken.objects.all().delete()

    assert post_refresh(api_client, raw).status_code == 401


@pytest.mark.django_db
def test_refresh_rejects_inactive_user_without_revoking(api_client, user):
    raw = new_refresh(user)
    user.is_active = False
    user.save()

    response = post_refresh(api_client, raw)

    assert response.status_code == 401
    assert reason_of(raw) is None


@pytest.mark.django_db
def test_refresh_rejects_unverified_email_without_revoking(api_client, user):
    # Real case: registered while the check was off on the server
    raw = new_refresh(user)
    user.email_verified = False
    user.save()

    response = post_refresh(api_client, raw)

    assert response.status_code == 401
    assert response.json() == INVALID
    assert reason_of(raw) is None


@pytest.mark.django_db
def test_refresh_allows_unverified_email_when_check_is_off(api_client, user, settings):
    settings.EMAIL_VERIFICATION_REQUIRED = False
    user.email_verified = False
    user.save()

    assert post_refresh(api_client, new_refresh(user)).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("data", [{}, {"refresh": ""}, {"refresh": None}])
def test_refresh_requires_token(api_client, data):
    response = api_client.post(URL, data, format="json")

    assert response.status_code == 400
    assert response.json() == invalid_input(
        {"refresh": [("required", "Потрібен refresh-токен")]}
    )


@pytest.mark.django_db
def test_refresh_works_with_broken_auth_header(api_client, user):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer broken.token")

    assert post_refresh(api_client, new_refresh(user)).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_two_concurrent_refreshes_with_same_token(user, monkeypatch):
    # Real race: two threads, two DB connections. A pause after reading the
    # revocation widens the race window: without the lock both requests
    # would read "not revoked" and both get a new pair.
    original = tokens._get_revocation

    def slow_get_revocation(outstanding):
        result = original(outstanding)
        time.sleep(0.3)
        return result

    monkeypatch.setattr(tokens, "_get_revocation", slow_get_revocation)
    raw = new_refresh(user)
    start = threading.Barrier(2)
    statuses = []

    def worker():
        try:
            start.wait()
            statuses.append(post_refresh(APIClient(), raw).status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # One wins, the other is a reuse: it fails and ends all sessions,
    # including the pair the winner has just received
    assert sorted(statuses) == [200, 401]
    assert not OutstandingToken.objects.filter(
        user=user, revocation__isnull=True
    ).exists()
