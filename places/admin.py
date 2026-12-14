from django.contrib import admin

from .models import City, Establishment, EstablishmentPhoto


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
    extra = 0
    max_num = 3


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
