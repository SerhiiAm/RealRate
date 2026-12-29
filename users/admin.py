from axes.models import AccessFailureLog, AccessLog
from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm as BaseUserChangeForm
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from . import services
from .models import User

# Always empty with our AXES_* settings. "Access attempts" stays: deleting a
# record there unlocks the visitor before the 15 minutes end
admin.site.unregister([AccessFailureLog, AccessLog])


class UserChangeForm(BaseUserChangeForm):
    # The admin can only remove a photo (e.g. an offensive one), not upload:
    # an upload here would skip the resizing and the EXIF (GPS) removal
    remove_photo = forms.BooleanField(required=False, label=_("Remove photo"))


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin for the custom User model: email instead of username.

    Access is controlled only by role: is_staff / is_superuser are set by
    User.save(), so they are not editable here.
    """

    form = UserChangeForm
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (
            _("Personal info"),
            {"fields": ("first_name", "last_name", "photo_preview", "remove_photo")},
        ),
        (_("Permissions"), {"fields": ("is_active", "role", "email_verified")}),
        (_("Important dates"), {"fields": ("last_login", "date_joined")}),
    )
    readonly_fields = ("photo_preview",)

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "password1", "password2", "role"),
            },
        ),
    )

    def get_readonly_fields(self, request, obj=None):
        """An admin can't change their own role or active status.

        Otherwise one click locks them out of the admin panel.
        """
        readonly = super().get_readonly_fields(request, obj)
        if obj is not None and obj.pk == request.user.pk:
            return (*readonly, "role", "is_active")
        return readonly

    @admin.display(description=_("photo"))
    def photo_preview(self, obj):
        if not obj.photo:
            return "—"
        return format_html(
            '<a href="{0}" target="_blank"><img src="{0}" width="128" alt=""></a>',
            obj.photo.url,
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if form.cleaned_data.get("remove_photo"):
            # Same as the user's own DELETE: the file goes too
            services.remove_photo(obj)

    list_display = ("email", "first_name", "last_name", "role")
    list_filter = ("role", "is_active", "email_verified")
    search_fields = ("email", "first_name", "last_name")
    ordering = ("email",)
