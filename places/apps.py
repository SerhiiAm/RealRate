from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class PlacesConfig(AppConfig):
    name = "places"
    verbose_name = _("Cities and establishments")

    def ready(self):
        from . import signals  # noqa: F401  (connects the receivers)
