"""Refresh token rotation and revocation with reuse (theft) detection.

simplejwt's own refresh view checks the blacklist and blacklists the token in
two separate steps, so two concurrent requests with the same token both get a
new pair. Here every change of a user's tokens first locks the user's row:
operations on one user's tokens run one after another, and since the lock is
always the same (the user row), they can't deadlock.
"""

from django.conf import settings
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import RefreshToken

from .models import RefreshTokenRevocation, User
from .verification import verification_required

Reason = RefreshTokenRevocation.Reason

INVALID_REFRESH_MESSAGE = _("Invalid or expired refresh token")

# When the user logged in (Unix time); copied to every next refresh token
LOGIN_AT_CLAIM = "login_at"


def _invalid_refresh():
    return AuthenticationFailed(INVALID_REFRESH_MESSAGE, code="invalid_refresh_token")


class _RefreshTokenNoBlacklistCheck(RefreshToken):
    """Checks signature, expiry and type, but not the blacklist.

    The stock check would reject a revoked token before we can tell
    whether it is a theft; we check revocation ourselves under a lock.
    """

    def check_blacklist(self):
        pass


def _decode(raw_token):
    try:
        return _RefreshTokenNoBlacklistCheck(raw_token)
    except TokenError:
        raise _invalid_refresh() from None


def _get_outstanding(token):
    try:
        outstanding = OutstandingToken.objects.get(jti=token["jti"])
    except OutstandingToken.DoesNotExist:
        raise _invalid_refresh() from None
    if outstanding.user_id is None:  # the user was deleted
        raise _invalid_refresh()
    return outstanding


def _lock_user(user_id):
    """Lock the user's row until the transaction ends (call inside atomic)."""
    return User.objects.select_for_update().get(pk=user_id)


def _get_revocation(outstanding):
    # Read AFTER the lock: sees what a concurrent request has just committed
    return RefreshTokenRevocation.objects.filter(token=outstanding).first()


def _revoke(outstanding, reason):
    BlacklistedToken.objects.get_or_create(token=outstanding)
    RefreshTokenRevocation.objects.get_or_create(
        token=outstanding, defaults={"reason": reason}
    )


def revoke_all_refresh_tokens(user_id, reason):
    """End all sessions: revoke every still active refresh token of the user.

    reason: REUSE_DETECTED (theft), PASSWORD_RESET or PASSWORD_CHANGED.
    Only ROTATED tokens count as theft when sent again (see
    rotate_refresh_token and revoke_refresh_token), so a token revoked here
    never ends sessions created later.

    Bulk inserts: the number of queries doesn't grow with the number of
    sessions. ignore_conflicts skips tokens that already have a row (both
    are one-to-one), like get_or_create in _revoke.
    """
    with transaction.atomic():
        _lock_user(user_id)
        active_ids = list(
            OutstandingToken.objects.filter(
                user_id=user_id, revocation__isnull=True
            ).values_list("pk", flat=True)
        )
        BlacklistedToken.objects.bulk_create(
            [BlacklistedToken(token_id=pk) for pk in active_ids],
            ignore_conflicts=True,
        )
        RefreshTokenRevocation.objects.bulk_create(
            [RefreshTokenRevocation(token_id=pk, reason=reason) for pk in active_ids],
            ignore_conflicts=True,
        )


def _next_refresh_token(user, old):
    """A new refresh token of the same session.

    It lives as long as any other, but not longer than SESSION_LIFETIME
    after the login: then the user has to enter the password again.
    """
    new = RefreshToken.for_user(user)
    # The first token of a session has no claim: it was issued at the login
    login_at = old.get(LOGIN_AT_CLAIM, old["iat"])
    session_end = login_at + int(settings.SESSION_LIFETIME.total_seconds())
    new[LOGIN_AT_CLAIM] = login_at
    new["exp"] = min(new["exp"], session_end)
    return new


def rotate_refresh_token(raw_token):
    """Exchange a refresh token for a new pair; revoke the old one.

    Reuse of a token that was already exchanged means it was stolen:
    all sessions of the user are ended (the thief's and the owner's).
    """
    old = _decode(raw_token)
    outstanding = _get_outstanding(old)

    with transaction.atomic():
        user = _lock_user(outstanding.user_id)
        revocation = _get_revocation(outstanding)

        # Unconfirmed email: e.g. registered while the check was turned off
        # on the server, then it was turned on
        if revocation is None and user.is_active and not verification_required(user):
            _revoke(outstanding, Reason.ROTATED)
            new = _next_refresh_token(user, old)
            return {"access": str(new.access_token), "refresh": str(new)}

    if revocation is not None and revocation.reason == Reason.ROTATED:
        # Own transaction, committed even though this request fails
        revoke_all_refresh_tokens(outstanding.user_id, Reason.REUSE_DETECTED)
    # LOGOUT / REUSE_DETECTED / PASSWORD_RESET / PASSWORD_CHANGED: an old tab,
    # a retry or another device after a password reset or change, not a theft
    raise _invalid_refresh()


def revoke_refresh_token(raw_token):
    """Logout: revoke this refresh token only; other sessions stay.

    Idempotent: a token that was already logged out (double click, retry) or
    revoked by a password reset or change is left as is.

    A token that was already exchanged means someone else has refreshed the
    session: all sessions of the user are ended, as in rotate_refresh_token.
    No error here: the user wanted to log out and is logged out.
    """
    outstanding = _get_outstanding(_decode(raw_token))

    with transaction.atomic():
        _lock_user(outstanding.user_id)
        revocation = _get_revocation(outstanding)
        if revocation is None:
            _revoke(outstanding, Reason.LOGOUT)
        elif revocation.reason == Reason.ROTATED:
            revoke_all_refresh_tokens(outstanding.user_id, Reason.REUSE_DETECTED)
