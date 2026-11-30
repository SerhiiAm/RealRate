"""Password reset ("forgot password"): the link in the email.

The token is Django's own password reset token: a signature (HMAC with
SECRET_KEY) over the user's password hash, last_login and email. Nothing is
stored in the database: the link stops working by itself once the password
is changed (one-time) or after PASSWORD_RESET_TIMEOUT (1 hour). Logging in
also changes last_login, so it breaks links sent earlier too.
"""

from django.contrib.auth.tokens import default_token_generator
from django.utils.translation import gettext_lazy as _

from .verification import frontend_link, send_email_on_commit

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
