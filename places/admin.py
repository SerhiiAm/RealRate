from django.contrib import admin
from django.forms import BaseInlineFormSet, ModelForm, ValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from config.photos import prepare_photo

from .models import City, Establishment, EstablishmentPhoto, Review

ESTABLISHMENT_PHOTO_MAX_SIDE = 1280


class EstablishmentPhotoForm(ModelForm):
    def clean_image(self):
        image = self.cleaned_data["image"]
        if self.instance.pk:
            return image
        try:
            photo = prepare_photo(image, ESTABLISHMENT_PHOTO_MAX_SIDE)
        except serializers.ValidationError as error:
            raise ValidationError(error.detail[0]) from None
        photo.name = "photo.jpg"
        return photo


class EstablishmentPhotoInlineFormSet(BaseInlineFormSet):
    default_error_messages = {
        "too_many_forms": _("You can add at most %(num)d photos.")
    }


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "is_active",
    )
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    readonly_fields = ("name",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class EstablishmentPhotoInline(admin.TabularInline):
    model = EstablishmentPhoto
    formset = EstablishmentPhotoInlineFormSet
    form = EstablishmentPhotoForm
    extra = 0
    max_num = 3

    def get_formset(self, request, obj=None, **kwargs):
        return super().get_formset(request, obj, validate_max=True, **kwargs)

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Establishment)
class EstablishmentAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "type",
        "city",
        "address",
    )
    list_filter = (
        "type",
        "city",
    )
    search_fields = (
        "name",
        "address",
    )
    inlines = (EstablishmentPhotoInline,)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        "author",
        "establishment",
        "overall_rating",
        "created_at",
    )
    list_filter = ("establishment",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
