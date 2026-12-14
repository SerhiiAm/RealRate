import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _


class EstablishmentType(models.TextChoices):
    RESTAURANT_CAFE = "restaurant_cafe", _("Restaurants and Cafes")
    MEDICAL_FACILITY = "medical_facility", _("Medical Facilities")
    VETERINARY_CLINIC = "veterinary_clinic", _("Veterinary Clinics")
    AUTO_SERVICE = "auto_service", _("Auto Services")
    BEAUTY_SALON = "beauty_salon", _("Beauty Salons")
    HOTEL = "hotel", _("Hotels")


def establishment_photo_path(instance, filename):
    """Random name: can't be guessed from the establishment id, and a new photo gets a
    new URL, so browsers don't show the old one from their cache.

    Always .jpg: every uploaded photo is saved as JPEG.
    """
    return f"establishments/photos/{uuid.uuid4().hex}.jpg"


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


class Establishment(models.Model):
    name = models.CharField(max_length=150, verbose_name=_("name"))
    type = models.CharField(
        max_length=30, choices=EstablishmentType.choices, verbose_name=_("type")
    )
    city = models.ForeignKey(
        City,
        related_name="establishments",
        on_delete=models.PROTECT,
        verbose_name=_("city"),
    )
    address = models.CharField(max_length=255, verbose_name=_("address"))
    description = models.TextField(verbose_name=_("description"), blank=True)
    phone = models.CharField(max_length=20, verbose_name=_("phone number"), blank=True)
    website = models.URLField(verbose_name=_("website"), blank=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = _("establishment")
        verbose_name_plural = _("establishments")
        constraints = [
            models.UniqueConstraint(
                fields=["name", "city", "address"],
                name="unique_establishment_name_city_address",
                violation_error_message=_(
                    "This establishment already exists at this address."
                ),
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.city_id is None:
            return
        if self.city.is_active:
            return
        if Establishment.objects.filter(pk=self.pk, city_id=self.city_id).exists():
            return
        raise ValidationError(
            {
                "city": _(
                    "The city selected is not active. Please select a different city."
                )
            }
        )


class EstablishmentPhoto(models.Model):
    establishment = models.ForeignKey(
        Establishment,
        related_name="photos",
        on_delete=models.CASCADE,
        verbose_name=_("establishment"),
    )
    image = models.ImageField(
        upload_to=establishment_photo_path, verbose_name=_("photo")
    )

    class Meta:
        ordering = ["id"]
        verbose_name = _("photo")
        verbose_name_plural = _("photos")

    def __str__(self):
        return self.image.name
