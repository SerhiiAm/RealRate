"""Email backend for local development: prints emails as readable text."""

from django.core.mail.backends import console


class ReadableConsoleEmailBackend(console.EmailBackend):
    """Like Django's console backend, but the text is readable.

    Django prints the raw email, where Ukrainian text is encoded (base64),
    so links from emails can't be copied from the worker logs.
    """

    def write_message(self, message):
        self.stream.write(
            f"To: {', '.join(message.to)}\n"
            f"Subject: {message.subject}\n\n"
            f"{message.body}\n"
        )
        self.stream.write("-" * 79 + "\n")
