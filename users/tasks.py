from celery import shared_task
from django.core.mail import send_mail

# How many times to retry after a failed send (on top of the first attempt).
EMAIL_MAX_RETRIES = 5
# Pauses before retries: random, up to 10, 20, 40, 80, 160 seconds, so a mail
# server that is down for a few minutes doesn't lose the email. Random, so
# many failed emails don't hit the server again at the same moment.
EMAIL_RETRY_BACKOFF_SECONDS = 10


@shared_task(
    # OSError covers mail server errors (smtplib.SMTPException is a subclass),
    # refused connections and timeouts
    autoretry_for=(OSError,),
    max_retries=EMAIL_MAX_RETRIES,
    retry_backoff=EMAIL_RETRY_BACKOFF_SECONDS,
)
def send_email(subject, message, recipient):
    """Send one plain-text email from DEFAULT_FROM_EMAIL.

    Arguments must be plain strings: Celery stores them in Redis as JSON,
    so lazy translations (gettext_lazy) must be turned into str first.
    """
    send_mail(subject, message, None, [recipient])
