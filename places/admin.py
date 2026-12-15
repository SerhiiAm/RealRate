from django.contrib import admin
from django.forms import BaseInlineFormSet
from django.utils.translation import gettext_lazy as _

from .models import City, Establishment, EstablishmentPhoto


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
