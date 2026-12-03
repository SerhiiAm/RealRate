import unicodedata

import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from users.models import Role, User
from users.serializers import ProfileSerializer
from users.tests.errors import error, invalid_input
from users.tests.test_register import FIRST_NAME_INVALID, LAST_NAME_INVALID

URL = reverse("profile:me")
FIRST_NAME_REQUIRED = ("required", "Вкажіть ім’я")

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return User.objects.create_user(
        "ivan@mail.com",
        "Str0ng-pass!",
        first_name="Іван",
        last_name="Шевченко",
        email_verified=True,
    )


@pytest.fixture
def api_client(user):
    """Logged in as `user` with a real access token (not force_authenticate)."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


def user_block(user):
    return {
        "id": user.id,
        "email": "ivan@mail.com",
        "first_name": user.first_name,
        "last_name": user.last_name,
        "role": "user",
        "photo": None,
    }


def test_get_returns_my_profile(api_client, user):
    response = api_client.get(URL)

    assert response.status_code == 200
    assert response.json() == {
        "id": user.id,
        "email": "ivan@mail.com",
        "first_name": "Іван",
        "last_name": "Шевченко",
        "role": "user",
        "photo": None,
    }


@pytest.mark.parametrize("method", ["get", "patch"])
def test_photo_is_a_full_url(api_client, user, method):
    # Only the name is stored in the database; the file itself is not needed here
    user.photo.name = "users/photos/abc.jpg"
    user.save()

    response = getattr(api_client, method)(URL, {}, format="json")

    assert response.json()["photo"] == "http://testserver/media/users/photos/abc.jpg"


@pytest.mark.parametrize("method", ["get", "patch"])
def test_requires_access_token(method):
    response = getattr(APIClient(), method)(URL, {"first_name": "Петро"}, format="json")

    assert response.status_code == 401
    assert response.json() == error("not_authenticated", "Потрібно увійти в акаунт")


def test_deactivated_user_is_rejected_at_once(api_client, user):
    # Banned in the admin panel while the access token is still valid
    User.objects.filter(pk=user.pk).update(is_active=False)

    response = api_client.get(URL)

    assert response.status_code == 401
    assert response.json() == error("user_inactive", "Акаунт деактивовано")


def test_patch_changes_both_names(api_client, user):
    response = api_client.patch(
        URL, {"first_name": "Петро", "last_name": "Коваль"}, format="json"
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert (user.first_name, user.last_name) == ("Петро", "Коваль")
    assert response.json() == user_block(user)


@pytest.mark.parametrize(
    ("data", "stored"),
    [
        # a field that is not sent stays as it is
        ({"first_name": "Петро"}, ("Петро", "Шевченко")),
        ({"last_name": "Коваль"}, ("Іван", "Коваль")),
        ({}, ("Іван", "Шевченко")),
        # "" clears the optional last name
        ({"last_name": ""}, ("Іван", "")),
        # same normalization as in registration
        ({"first_name": unicodedata.normalize("NFD", "Їжак")}, ("Їжак", "Шевченко")),
        ({"first_name": " Петро "}, ("Петро", "Шевченко")),
    ],
)
def test_patch_changes_only_sent_fields(api_client, user, data, stored):
    response = api_client.patch(URL, data, format="json")

    assert response.status_code == 200
    user.refresh_from_db()
    assert (user.first_name, user.last_name) == stored
    assert response.json() == user_block(user)


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({"first_name": ""}, {"first_name": [FIRST_NAME_REQUIRED]}),
        ({"first_name": None}, {"first_name": [FIRST_NAME_REQUIRED]}),
        ({"first_name": "І"}, {"first_name": [FIRST_NAME_INVALID]}),
        ({"first_name": "Іван2"}, {"first_name": [FIRST_NAME_INVALID]}),
        ({"last_name": None}, {"last_name": [LAST_NAME_INVALID]}),
        ({"last_name": "К"}, {"last_name": [LAST_NAME_INVALID]}),
        ({"first_name": "Петро'"}, {"first_name": [FIRST_NAME_INVALID]}),
        ({"last_name": "Шевченко'"}, {"last_name": [LAST_NAME_INVALID]}),
        # both wrong: all errors at once, nothing is saved
        (
            {"first_name": "І", "last_name": "К"},
            {"first_name": [FIRST_NAME_INVALID], "last_name": [LAST_NAME_INVALID]},
        ),
        # one right, one wrong: the right one is not saved either
        ({"first_name": "Петро", "last_name": "К"}, {"last_name": [LAST_NAME_INVALID]}),
    ],
)
def test_patch_rejects_invalid_names(api_client, user, data, errors):
    response = api_client.patch(URL, data, format="json")

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)
    user.refresh_from_db()
    assert (user.first_name, user.last_name) == ("Іван", "Шевченко")


def test_patch_ignores_email_role_and_other_fields(api_client, user):
    data = {
        "email": "thief@mail.com",
        "role": "admin",
        "is_staff": True,
        "is_superuser": True,
        "is_active": False,
        "email_verified": False,
        "id": 999,
        "password": "N3w-pass!",
    }

    response = api_client.patch(URL, data, format="json")

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.email == "ivan@mail.com"
    assert user.role == Role.USER
    assert user.is_staff is False
    assert user.is_superuser is False
    assert user.is_active is True
    assert user.email_verified is True
    assert user.id != 999
    assert user.check_password("Str0ng-pass!")
    assert response.json() == user_block(user)


def test_patch_does_not_undo_ban_made_at_the_same_moment(api_client, user, monkeypatch):
    # The admin bans the user after the request has already loaded the user
    # (authentication) but before the new name is saved
    def validate_and_ban(self, value):
        User.objects.filter(pk=user.pk).update(is_active=False)
        return value

    monkeypatch.setattr(ProfileSerializer, "validate_first_name", validate_and_ban)

    response = api_client.patch(URL, {"first_name": "Петро"}, format="json")

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.first_name == "Петро"
    assert user.is_active is False


@pytest.mark.parametrize("method", ["put", "post", "delete"])
def test_other_methods_are_not_allowed(api_client, method):
    response = getattr(api_client, method)(URL, {"first_name": "Петро"}, format="json")

    assert response.status_code == 405
    assert response.json()["code"] == "method_not_allowed"
