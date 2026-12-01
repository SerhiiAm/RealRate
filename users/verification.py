"""Email verification: the link in the email and its check.

The link holds two parts: uid (the user's id, base64) and token (a signature).
Nothing is stored in the database: the token is a signature (HMAC with
SECRET_KEY) over the user's state, so it stops working by itself when
the state changes (the email gets verified) or after 24 hours.
"""

from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.db import transaction
from django.utils.crypto import constant_time_compare
from django.utils.encoding import force_bytes
from django.utils.http import (
    base36_to_int,
    urlsafe_base64_decode,
    urlsafe_base64_encode,
)
from django.utils.translation import gettext_lazy as _

from .tasks import send_email

EMAIL_SUBJECT = _("Confirm your email on RealRate")
EMAIL_BODY = _(
    # No name: users created in the admin panel may not have one
    "Hello!\n\n"
    "To confirm your email, open this link (it works for 24 hours):\n"
    "{link}\n\n"
    "If you didn't register on RealRate, just ignore this email."
)


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """Django's password reset token, adapted for email verification.

    - Own key_salt: a reset token can't be used as a verification token.
    - The signature covers email_verified, so after the first use the same
      link no longer matches (one-time). It does NOT cover the password and
      last_login (Django's reset token does): logging in must not break
      the link.
    - Own lifetime (24 hours): Django's check_token uses the global
      PASSWORD_RESET_TIMEOUT, which is meant for password reset.
    """

    key_salt = "users.verification.EmailVerificationTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{user.email}{user.email_verified}{timestamp}"

    def check_token(self, user, token):
        if not (user and token):
            return False
        try:
            timestamp_b36, _signature = token.split("-")
            timestamp = base36_to_int(timestamp_b36)
        except ValueError:
            return False

        age = self._num_seconds(self._now()) - timestamp
        if age > settings.EMAIL_VERIFICATION_TIMEOUT.total_seconds():
            return False

        # Same check as Django's: the old SECRET_KEY still works during
        # a key change (SECRET_KEY_FALLBACKS)
        return any(
            constant_time_compare(
                self._make_token_with_timestamp(user, timestamp, secret), token
            )
            for secret in [self.secret, *self.secret_fallbacks]
        )


email_verification_token = EmailVerificationTokenGenerator()


def verification_required(user):
    """True if this user may not log in yet: the email isn't confirmed.

    With DJANGO_EMAIL_VERIFICATION_REQUIRED=False nobody is stopped.
    """
    return settings.EMAIL_VERIFICATION_REQUIRED and not user.email_verified


def encode_uid(user):
    return urlsafe_base64_encode(force_bytes(user.pk))


def decode_uid(uid):
    """uid from the link -> user id, or None if it isn't a valid id."""
    try:
        return int(urlsafe_base64_decode(uid).decode())
    except ValueError:
        # Broken base64 or not a number (UnicodeDecodeError is a ValueError)
        return None


def frontend_page(page):
    """Address of a frontend page, e.g. "http://site/forgot-password"."""
    # Without a trailing "/": "http://site/" must not give "http://site//verify-email"
    return f"{settings.FRONTEND_URL.rstrip('/')}/{page}"


def frontend_link(page, user, token):
    """Link from an email to a frontend page that sends uid and token to the API."""
    query = urlencode({"uid": encode_uid(user), "token": token})
    return f"{frontend_page(page)}?{query}"


def verification_link(user):
    return frontend_link(
        "verify-email", user, email_verification_token.make_token(user)
    )


def send_email_on_commit(subject, body, email):
    """Queue an email once the current transaction is saved.

    on_commit: the worker must not get the job before the data it is about
    is in the database (and must get nothing if the transaction is rolled
    back). robust: if the queue (Redis) is down, the error is logged instead
    of turning a successful request into a 500; the user can ask for the
    email again.
    """
    # str(): task arguments go to Redis as JSON, lazy texts can't
    subject, body = str(subject), str(body)
    transaction.on_commit(lambda: send_email.delay(subject, body, email), robust=True)


def send_verification_email(user):
    body = str(EMAIL_BODY).format(link=verification_link(user))
    send_email_on_commit(EMAIL_SUBJECT, body, user.email)
