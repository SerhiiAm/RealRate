"""Business logic of registration, email verification, login, password
reset, profile, profile photo and password change (views only accept and
answer).

Refresh and logout live in tokens.py.
"""

from django.contrib.auth.models import update_last_login
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework_simplejwt.tokens import RefreshToken

from config.photos import delete_photo_file_on_commit

from .models import RefreshTokenRevocation, User
from .password_reset import (
    password_reset_token,
    send_password_changed_email,
    send_password_reset_email,
)
from .serializers import (
    EMAIL_TAKEN_CODE,
    EMAIL_TAKEN_MESSAGE,
    current_password_invalid_errors,
    password_rules_errors,
)
from .tokens import revoke_all_refresh_tokens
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


def _find_by_email(email):
    return User.objects.filter(
        email__iexact=User.objects.normalize_email(email)
    ).first()


def resend_verification_email(email):
    """Send the email again, but only to a user who needs it.

    The caller always answers the same, so nobody can find out which emails
    are registered. Deactivated users get nothing.
    """
    user = _find_by_email(email)
    if user is not None and user.is_active and not user.email_verified:
        send_verification_email(user)


def request_password_reset(email):
    """Send the password reset link to an active user.

    The caller always answers the same (see resend_verification_email).
    An unconfirmed email gets the link too: someone may have registered
    with this email, and the owner takes the account back this way.
    """
    user = _find_by_email(email)
    if user is not None and user.is_active:
        send_password_reset_email(user)


def update_profile(user, **fields):
    """Save the changed profile fields (first and last name).

    Only these columns are written: a ban (or another change) made in the
    admin panel at the same moment must not be overwritten with old values.
    Nothing to change -> nothing is written.
    """
    for name, value in fields.items():
        setattr(user, name, value)
    user.save(update_fields=list(fields))


def set_photo(user, photo):
    """Save a new profile photo (already checked by prepare_photo).

    The user's row is locked: two uploads at once are handled one after
    another, and each deletes the photo it replaced, so no file is left
    behind. The old file is deleted only after the save; if anything fails,
    the new file is deleted and the old photo stays.
    """
    new_name = None
    try:
        with transaction.atomic():
            locked = User.objects.select_for_update().get(pk=user.pk)
            old_name = locked.photo.name
            # Writes the file; the name comes from user_photo_path
            locked.photo.save("photo.jpg", photo, save=False)
            new_name = locked.photo.name
            locked.save(update_fields=["photo"])
            delete_photo_file_on_commit(old_name)
    except Exception:
        if new_name:
            default_storage.delete(new_name)
        raise
    # The caller's object shows the new photo in the answer
    user.photo = new_name


def remove_photo(user):
    """Remove the profile photo. No photo -> nothing to do, not an error."""
    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=user.pk)
        old_name = locked.photo.name
        if old_name:
            locked.photo = ""
            locked.save(update_fields=["photo"])
            delete_photo_file_on_commit(old_name)
    user.photo = ""


def change_password(user, *, current_password, password):
    """Change the password of the logged-in user; other devices log out.

    All refresh tokens of the user are revoked (also this device's), then
    this device gets a new pair: it stays logged in, the others don't.
    A revoked token sent again is not a theft (reason PASSWORD_CHANGED).

    The user's row is locked and the current password is checked again
    under the lock (the serializer checked the row loaded before): two
    submits at once are handled one after another, and the second one
    already sees the new password -> "current password is incorrect".
    """
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        if not user.check_password(current_password):
            raise serializers.ValidationError(
                {"current_password": current_password_invalid_errors()}
            )

        user.set_password(password)
        user.save(update_fields=["password"])
        revoke_all_refresh_tokens(
            user.pk, RefreshTokenRevocation.Reason.PASSWORD_CHANGED
        )
        # Sent only if everything above is saved (on commit)
        send_password_changed_email(user)
        # After revoking: the new pair must not be revoked too
        return log_in(user)


def reset_password(*, uid, token, password):
    """Set the new password from the reset link and end all sessions.

    The user's row is locked (as in verify_email): two submits at once are
    handled one after another, and the second one already sees the new
    password hash, so the token no longer matches -> InvalidLink.

    Also confirms the email: the link came to it. The user is NOT logged in:
    the frontend sends them to the login page.
    """
    user_id = decode_uid(uid)
    if user_id is None:
        raise InvalidLink()

    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if (
            user is None
            or not user.is_active
            or not password_reset_token.check_token(user, token)
        ):
            raise InvalidLink()

        # Needs the user: "too similar to the email/name"
        errors = password_rules_errors(password, user)
        if errors:
            raise serializers.ValidationError({"password": errors})

        user.set_password(password)
        user.email_verified = True
        user.save(update_fields=["password", "email_verified"])
        # Whoever knew the old password (or holds a session) is logged out
        revoke_all_refresh_tokens(user.pk, RefreshTokenRevocation.Reason.PASSWORD_RESET)
