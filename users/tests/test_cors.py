import importlib
import os
from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.urls import reverse
from rest_framework.test import APIClient

import config.settings
from config.env import env_list

URL = reverse("users:login")
FRONTEND = "http://localhost:5173"
ALLOW_ORIGIN = "Access-Control-Allow-Origin"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def frontend_allowed(settings):
    settings.CORS_ALLOWED_ORIGINS = [FRONTEND, "http://127.0.0.1:5173"]


@pytest.fixture
def api_client():
    return APIClient()


def preflight(client, origin):
    """What the browser asks before a POST with a token from another origin."""
    return client.options(
        URL,
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization, content-type",
    )


# --- browser behavior ---


@pytest.mark.parametrize("origin", [FRONTEND, "http://127.0.0.1:5173"])
def test_frontend_may_call_api(api_client, origin):
    response = api_client.post(URL, {}, format="json", HTTP_ORIGIN=origin)

    assert response[ALLOW_ORIGIN] == origin


@pytest.mark.parametrize(
    "origin",
    [
        "http://evil.example.com",
        "http://localhost:3000",  # same computer, other port
        "https://localhost:5173",  # other scheme
    ],
)
def test_other_sites_may_not(api_client, origin):
    response = api_client.post(URL, {}, format="json", HTTP_ORIGIN=origin)

    assert ALLOW_ORIGIN not in response


def test_preflight_allows_post_with_token_header(api_client):
    response = preflight(api_client, FRONTEND)

    assert response.status_code == 200
    assert response[ALLOW_ORIGIN] == FRONTEND
    assert "POST" in response["Access-Control-Allow-Methods"]
    allowed_headers = response["Access-Control-Allow-Headers"]
    assert "authorization" in allowed_headers
    assert "content-type" in allowed_headers


def test_preflight_from_other_site_gets_no_permission(api_client):
    response = preflight(api_client, "http://evil.example.com")

    assert ALLOW_ORIGIN not in response


def test_address_without_scheme_stops_start(settings):
    """A typo in DJANGO_CORS_ALLOWED_ORIGINS must not pass silently."""
    settings.CORS_ALLOWED_ORIGINS = ["localhost:5173"]

    with pytest.raises(SystemCheckError, match="corsheaders.E013"):
        call_command("check")


def test_cookies_are_not_allowed(api_client):
    """We send the token in a header, cookies are not part of the API."""
    response = preflight(api_client, FRONTEND)

    assert "Access-Control-Allow-Credentials" not in response


# --- reading the list from the environment ---


def test_env_list_splits_and_trims():
    env = {"X": " http://a.com , http://b.com ,, "}

    assert env_list(env, "X", "") == ["http://a.com", "http://b.com"]


def test_env_list_missing_variable_uses_default():
    assert env_list({}, "X", "a,b") == ["a", "b"]


def test_env_list_empty_variable_allows_nothing():
    assert env_list({"X": ""}, "X", "a,b") == []


def origins_from_settings(env):
    """Run settings.py again with this environment and read the result."""
    with mock.patch.dict(os.environ, env, clear=True):
        origins = importlib.reload(config.settings).CORS_ALLOWED_ORIGINS
    importlib.reload(config.settings)  # back to the real environment
    return origins


def test_default_allows_frontend_dev_server():
    env = {
        key: value
        for key, value in os.environ.items()
        if key != "DJANGO_CORS_ALLOWED_ORIGINS"
    }

    assert origins_from_settings(env) == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_origins_come_from_environment():
    env = {**os.environ, "DJANGO_CORS_ALLOWED_ORIGINS": "https://realrate.example.com"}

    assert origins_from_settings(env) == ["https://realrate.example.com"]
