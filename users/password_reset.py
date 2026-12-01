"""Password emails: the reset link ("forgot password") and the notice
"your password was changed".

The token is Django's own password reset token: a signature (HMAC with
SECRET_KEY) over the user's password hash, last_login and email. Nothing is
stored in the database: the link stops working by itself once the password
is changed (one-time) or after PASSWORD_RESET_TIMEOUT (1 hour). Logging in
also changes last_login, so it breaks links sent earlier too.
"""

from django.contrib.auth.tokens import default_token_generator
from django.utils.translation import gettext_lazy as _

from .verification import frontend_link, frontend_page, send_email_on_commit

password_reset_token = default_token_generator

EMAIL_SUBJECT = _("Reset your password on RealRate")
EMAIL_BODY = _(
    "Hello!\n\n"
    "To set a new password, open this link (it works for 1 hour):\n"
    "{link}\n\n"
    "If you didn't ask to reset your password, just ignore this email: "
    "your password stays the same."
)


def password_reset_link(user):
    return frontend_link("reset-password", user, password_reset_token.make_token(user))


def send_password_reset_email(user):
    body = str(EMAIL_BODY).format(link=password_reset_link(user))
    send_email_on_commit(EMAIL_SUBJECT, body, user.email)


CHANGED_EMAIL_SUBJECT = _("Your password on RealRate was changed")
CHANGED_EMAIL_BODY = _(
    "Hello!\n\n"
    "The password of your RealRate account has just been changed.\n\n"
    "If it was you, there is nothing to do.\n\n"
    "If you didn't change your password, someone else has access to your "
    "account.\n"
    "Reset your password with this link, then all devices will be logged out:\n"
    "{link}"
)


def send_password_changed_email(user):
    """Tell the owner that the password was changed (after change password).

    If it wasn't them, they use "forgot password". The link leads to that
    page, not to a ready reset link: a reset link would work only 1 hour
    and would break when the thief logs in again (last_login); the page
    gives a fresh link whenever the owner opens it.
    """
    body = str(CHANGED_EMAIL_BODY).format(link=frontend_page("forgot-password"))
    send_email_on_commit(CHANGED_EMAIL_SUBJECT, body, user.email)
