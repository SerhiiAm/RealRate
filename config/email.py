"""Where emails go, built from environment variables."""

# Without a timeout a hanging mail server would block the worker forever
SMTP_TIMEOUT_SECONDS = 10


def build_mailers(env):
    """Return the MAILERS setting.

    EMAIL_HOST empty or missing: emails are printed to the console (logs),
    so local development works without a mail server.
    EMAIL_HOST set: emails are sent through that SMTP server.
    """
    host = env.get("EMAIL_HOST", "").strip()
    if not host:
        return {
            "default": {"BACKEND": "config.console_email.ReadableConsoleEmailBackend"}
        }

    return {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": host,
                "port": int(env.get("EMAIL_PORT", "587")),
                "username": env.get("EMAIL_HOST_USER", ""),
                "password": env.get("EMAIL_HOST_PASSWORD", ""),
                "use_tls": env.get("EMAIL_USE_TLS", "True") == "True",
                "use_ssl": env.get("EMAIL_USE_SSL", "False") == "True",
                "timeout": SMTP_TIMEOUT_SECONDS,
            },
        },
    }
