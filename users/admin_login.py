"""Limit of failed logins to the admin panel (django-axes, AXES_* settings).

The API login has its own limit (DRF throttling, scope "login"); DRF limits
don't work for the admin panel: its login page is a plain Django view.
"""

from axes.handlers.database import AxesDatabaseHandler
from rest_framework.throttling import BaseThrottle


class AdminLoginHandler(AxesDatabaseHandler):
    """Counts only failed logins to the admin panel.

    AXES_ONLY_ADMIN_SITE is not enough: it only turns the blocking off
    elsewhere. Failed API logins would still be counted, and the fifth one
    would get the lockout page instead of our JSON error.
    """

    def user_login_failed(self, sender, credentials, request=None, **kwargs):
        if self.is_admin_request(request):
            super().user_login_failed(sender, credentials, request, **kwargs)


def client_ip(request):
    """The same address as in the API limits (see NUM_PROXIES in settings)."""
    return BaseThrottle().get_ident(request)
