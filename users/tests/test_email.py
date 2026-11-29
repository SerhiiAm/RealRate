import io
from smtplib import SMTPException, SMTPServerDisconnected
from unittest import mock

import pytest
from django.conf import settings
from django.core.mail import EmailMessage

from config.console_email import ReadableConsoleEmailBackend
from config.email import SMTP_TIMEOUT_SECONDS, build_mailers
from users.tasks import EMAIL_MAX_RETRIES, send_email

CONSOLE = {"default": {"BACKEND": "config.console_email.ReadableConsoleEmailBackend"}}
SMTP_ENV = {
    "EMAIL_HOST": "smtp.example.com",
    "EMAIL_PORT": "465",
    "EMAIL_HOST_USER": "robot@example.com",
    "EMAIL_HOST_PASSWORD": "secret",
    "EMAIL_USE_TLS": "False",
    "EMAIL_USE_SSL": "True",
}


# --- where emails go (build_mailers) ---


@pytest.mark.parametrize("env", [{}, {"EMAIL_HOST": ""}, {"EMAIL_HOST": "  "}])
def test_no_email_host_prints_emails_to_console(env):
    assert build_mailers(env) == CONSOLE


def test_console_email_is_readable_text():
    # Django's own console backend prints Ukrainian text as base64
    stream = io.StringIO()
    email = EmailMessage(
        "Тема", "Відкрийте посилання:\nhttp://x/verify?a=1", to=["ivan@mail.com"]
    )

    ReadableConsoleEmailBackend(stream=stream).send_messages([email])

    assert stream.getvalue() == (
        "To: ivan@mail.com\n"
        "Subject: Тема\n\n"
        "Відкрийте посилання:\nhttp://x/verify?a=1\n" + "-" * 79 + "\n"
    )


def test_email_host_sends_through_smtp_with_env_values():
    assert build_mailers(SMTP_ENV) == {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": "smtp.example.com",
                "port": 465,
                "username": "robot@example.com",
                "password": "secret",
                "use_tls": False,
                "use_ssl": True,
                "timeout": SMTP_TIMEOUT_SECONDS,
            },
        },
    }


def test_smtp_defaults_port_587_with_tls():
    options = build_mailers({"EMAIL_HOST": "smtp.example.com"})["default"]["OPTIONS"]

    assert options["port"] == 587
    assert options["use_tls"] is True
    assert options["use_ssl"] is False
    assert options["username"] == ""
    assert options["password"] == ""


# --- send_email task ---


def test_sends_email_from_default_address(mailoutbox):
    send_email.delay("Тема", "Текст листа", "ivan@mail.com")

    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.subject == "Тема"
    assert email.body == "Текст листа"
    assert email.to == ["ivan@mail.com"]
    assert email.from_email == settings.DEFAULT_FROM_EMAIL


@pytest.mark.parametrize(
    "error",
    [
        SMTPServerDisconnected("server went away"),
        ConnectionRefusedError("server is down"),
        TimeoutError("server did not answer"),
    ],
)
def test_retries_after_mail_server_error(error):
    with mock.patch("users.tasks.send_mail", side_effect=[error, 1]) as send_mail:
        result = send_email.delay("Тема", "Текст", "ivan@mail.com")

    assert send_mail.call_count == 2
    assert result.state == "SUCCESS"


def test_retry_waits_before_next_attempt():
    error = SMTPException("temporary failure")
    with (
        mock.patch("users.tasks.send_mail", side_effect=[error, error, 1]),
        mock.patch.object(send_email, "retry", wraps=send_email.retry) as retry,
    ):
        send_email.delay("Тема", "Текст", "ivan@mail.com")

    assert retry.call_count == 2
    for call in retry.call_args_list:
        assert "countdown" in call.kwargs


def test_gives_up_after_max_retries():
    with mock.patch(
        "users.tasks.send_mail", side_effect=SMTPException("still failing")
    ) as send_mail:
        result = send_email.delay("Тема", "Текст", "ivan@mail.com")

    assert send_mail.call_count == EMAIL_MAX_RETRIES + 1
    assert result.state == "FAILURE"
    with pytest.raises(SMTPException):
        result.get()


def test_bug_in_code_is_not_retried():
    with mock.patch(
        "users.tasks.send_mail", side_effect=ValueError("bug")
    ) as send_mail:
        result = send_email.delay("Тема", "Текст", "ivan@mail.com")

    assert send_mail.call_count == 1
    assert result.state == "FAILURE"
    with pytest.raises(ValueError):
        result.get()
