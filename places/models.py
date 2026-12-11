from django.db import models
from django.utils.translation import gettext_lazy as _


class City(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name=_("name"))
    is_active = models.BooleanField(default=True, verbose_name=_("active"))

    class Meta:
        ordering = [
            "name",
        ]
        verbose_name = _("city")
        verbose_name_plural = _("cities")

    def __str__(self):
        return self.name
