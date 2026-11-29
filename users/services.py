"""Business logic of registration, email verification and login
(views only accept and answer).

Refresh and logout live in tokens.py.
"""

from django.contrib.auth.models import update_last_login
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User
from .serializers import EMAIL_TAKEN_CODE, EMAIL_TAKEN_MESSAGE
from .verification import (
    decode_uid,
    email_verification_token,
    send_verification_email,
)


class InvalidLink(APIException):
    """The link from an email doesn't work.

    One error for every reason (expired, already used, changed by hand,
    no such user, deactivated): the token can't tell expired from forged,
    and different answers would show which accounts exist.
    """

    status_code = 400
    default_detail = _("The link is invalid or expired")
    default_code = "invalid_link"


def log_in(user):
    """Set last_login and issue a new token pair (recorded for blacklisting)."""
    with transaction.atomic():
        update_last_login(None, user)
        refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def _create_user(email, first_name, last_name, password):
    try:
        # Savepoint: a failed INSERT must not break the outer transaction
        with transaction.atomic():
            return User.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
    except IntegrityError:
        # Race: the same email was registered between validation and INSERT
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                {"email": [EMAIL_TAKEN_MESSAGE]}, code=EMAIL_TAKEN_CODE
            ) from None
        raise


def register(*, email, first_name, last_name, password):
    """Create the user and send the confirmation email. No tokens:
    the user logs in by opening the link from the email.

    The email is queued only after the user is saved (see
    send_verification_email).
    """
    with transaction.atomic():
        user = _create_user(email, first_name, last_name, password)
        send_verification_email(user)
    return user


def verify_email(*, uid, token):
    """Confirm the email from the link and log the user in.

    The user's row is locked (same lock as for refresh tokens in tokens.py):
    two clicks at once are handled one after another, and the second one
    already sees email_verified=True, so the token no longer matches and
    it gets InvalidLink instead of a second token pair.
    """
    user_id = decode_uid(uid)
    if user_id is None:
        raise InvalidLink()

    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if (
            user is None
            or not user.is_active
            or not email_verification_token.check_token(user, token)
        ):
            raise InvalidLink()

        user.email_verified = True
        user.save(update_fields=["email_verified"])
        tokens = log_in(user)
    return user, tokens


def resend_verification_email(email):
    """Send the email again, but only to a user who needs it.

    The caller always answers the same, so nobody can find out which emails
    are registered. Deactivated users get nothing.
    """
    user = User.objects.filter(
        email__iexact=User.objects.normalize_email(email)
    ).first()
    if user is not None and user.is_active and not user.email_verified:
        send_verification_email(user)
