from django.contrib.auth import authenticate, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import exceptions, serializers
from rest_framework.exceptions import ErrorDetail
from rest_framework.fields import get_error_detail

from config.photos import INVALID_IMAGE_CODE, INVALID_IMAGE_MESSAGE, prepare_photo

from .models import User
from .validators import (
    EMAIL_INVALID_MESSAGE,
    normalize_and_validate_name,
    validate_email_domain,
)
from .verification import verification_required

FIRST_NAME_MESSAGE = _(
    "Name must be 2–20 characters, start and end with a letter and contain "
    "only letters, hyphens, or apostrophes"
)
LAST_NAME_MESSAGE = _(
    "Last name must be 2–20 characters, start and end with a letter and "
    "contain only letters, hyphens, or apostrophes"
)
EMAIL_TAKEN_MESSAGE = _("This email is already registered")
EMAIL_TAKEN_CODE = "email_taken"
# One message for a wrong password, an unknown email and an inactive account:
# otherwise anyone could find out which emails are registered
INVALID_CREDENTIALS_MESSAGE = _("Invalid email or password")
EMAIL_NOT_VERIFIED_MESSAGE = _("Please confirm your email")
CURRENT_PASSWORD_INVALID_MESSAGE = _("Current password is incorrect")


def required_messages(message):
    """Same message for a missing field, an empty string and null."""
    return {"required": message, "blank": message, "null": message}


def new_password_field(required_message):
    # trim_whitespace=False: a space must fail the rules, not be cut silently
    return serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
        error_messages=required_messages(required_message),
    )


def first_name_field():
    return serializers.CharField(
        error_messages=required_messages(_("Name is required")),
    )


def last_name_field():
    # null is checked in validated_last_name: DRF's "null" code would
    # become "required", which is wrong for an optional field.
    # The default is not used in PATCH (partial): a missing field stays as is.
    return serializers.CharField(
        required=False, allow_blank=True, default="", allow_null=True
    )


def validated_first_name(value):
    return normalize_and_validate_name(value, FIRST_NAME_MESSAGE)


def validated_last_name(value):
    """Optional: "" clears it, null is a wrong value."""
    if value is None:
        raise serializers.ValidationError(LAST_NAME_MESSAGE, code="invalid")
    if value == "":
        return value
    return normalize_and_validate_name(value, LAST_NAME_MESSAGE)


def password_rules_errors(password, user):
    """Errors of the platform's password rules, checked against the user's
    data too ("too similar to the email/name"). [] if the password is fine.

    get_error_detail keeps the codes (password_too_similar), not only texts.
    """
    try:
        password_validation.validate_password(password, user=user)
    except DjangoValidationError as exc:
        return get_error_detail(exc)
    return []


def passwords_mismatch_errors(attrs):
    if attrs["password"] != attrs["password_confirm"]:
        return [ErrorDetail(_("Passwords do not match"), code="passwords_do_not_match")]
    return []


def current_password_invalid_errors():
    """Change password: wrong current password. Used by the serializer and by
    the service (which checks the password again under the lock)."""
    return [
        ErrorDetail(CURRENT_PASSWORD_INVALID_MESSAGE, code="invalid_current_password")
    ]


class UserSerializer(serializers.ModelSerializer):
    """User block in responses (login, email verification, /me).

    photo: full URL or null. Full only when the view passes the request in
    the context, so always pass it.
    """

    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name", "role", "photo")
        read_only_fields = fields


class ProfileSerializer(serializers.Serializer):
    """Profile changes (PATCH /me): only the first and last name.

    Same rules as in registration. Anything else (email, role, ...) is ignored.
    """

    first_name = first_name_field()
    last_name = last_name_field()

    def validate_first_name(self, value):
        return validated_first_name(value)

    def validate_last_name(self, value):
        return validated_last_name(value)


# A file in Swagger (a "choose file" button), not a URL string
@extend_schema_field(OpenApiTypes.BINARY)
class PhotoField(serializers.FileField):
    """The uploaded file. Anything that is not a file gets the same error as
    a file that is not an image: for the user it is one case."""

    def to_internal_value(self, data):
        if data == "":  # the form field was sent without a file
            self.fail("required")
        try:
            return super().to_internal_value(data)
        except serializers.ValidationError:
            raise serializers.ValidationError(
                INVALID_IMAGE_MESSAGE, code=INVALID_IMAGE_CODE
            ) from None


class PhotoSerializer(serializers.Serializer):
    """Profile photo upload (PUT /me/photo/), multipart/form-data."""

    # Empty file allowed here: Pillow rejects it as "not an image"
    photo = PhotoField(
        allow_empty_file=True,
        error_messages=required_messages(_("Choose a photo")),
    )

    def validate_photo(self, value):
        return prepare_photo(value)


class AuthResponseSerializer(serializers.Serializer):
    """Response of login and email verification: user block + JWT pair.

    Used only to describe the response in Swagger.
    """

    user = UserSerializer()
    access = serializers.CharField()
    refresh = serializers.CharField()


class TokenPairSerializer(serializers.Serializer):
    """Response of refresh. Used only to describe it in Swagger."""

    access = serializers.CharField()
    refresh = serializers.CharField()


class RefreshSerializer(serializers.Serializer):
    """Input of refresh and logout."""

    refresh = serializers.CharField(
        error_messages=required_messages(_("Refresh token is required"))
    )


class LoginSerializer(serializers.Serializer):
    # CharField, not EmailField: a badly formatted email simply doesn't match
    # any account, so it gets the same "Invalid email or password"
    email = serializers.CharField(
        error_messages=required_messages(_("Email is required"))
    )
    # Not trimmed, same as in registration
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        style={"input_type": "password"},
        error_messages=required_messages(_("Password is required")),
    )

    def validate(self, attrs):
        # Django's backend: email lookup ignores case, inactive users are
        # rejected, and a password hash is still computed for unknown emails
        # (so the response time doesn't reveal whether the email exists)
        user = authenticate(
            request=self.context.get("request"),
            email=attrs["email"],
            password=attrs["password"],
        )
        if user is None:
            raise exceptions.AuthenticationFailed(
                INVALID_CREDENTIALS_MESSAGE, code="invalid_credentials"
            )
        # Only after the password check: otherwise anyone could find out
        # that an email is registered but not confirmed
        if verification_required(user):
            raise exceptions.PermissionDenied(
                EMAIL_NOT_VERIFIED_MESSAGE, code="email_not_verified"
            )
        attrs["user"] = user
        return attrs


class MessageSerializer(serializers.Serializer):
    """Response with a text only. Used only to describe it in Swagger."""

    message = serializers.CharField()


class VerifyEmailSerializer(serializers.Serializer):
    """Input of email verification: both values from the link in the email."""

    uid = serializers.CharField(error_messages=required_messages(_("uid is required")))
    token = serializers.CharField(
        error_messages=required_messages(_("token is required"))
    )


class ResendVerificationSerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
        error_messages={
            **required_messages(_("Email is required")),
            "invalid": EMAIL_INVALID_MESSAGE,
            "max_length": EMAIL_INVALID_MESSAGE,
        },
    )


class RegisterSerializer(serializers.Serializer):
    """Registration input. Only these five fields are accepted:
    anything else (role, is_staff, is_superuser, ...) is ignored.
    """

    # Declared explicitly (not ModelSerializer): no case-sensitive
    # UniqueValidator, our own case-insensitive check in validate_email.
    email = serializers.EmailField(
        max_length=254,
        validators=[validate_email_domain],
        error_messages={
            **required_messages(_("Email is required")),
            "invalid": EMAIL_INVALID_MESSAGE,
            "max_length": EMAIL_INVALID_MESSAGE,
        },
    )
    first_name = first_name_field()
    last_name = last_name_field()
    password = new_password_field(_("Password is required"))
    password_confirm = new_password_field(_("Please confirm your password"))

    def validate_email(self, value):
        email = User.objects.normalize_email(value)
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                EMAIL_TAKEN_MESSAGE, code=EMAIL_TAKEN_CODE
            )
        return email

    def validate_first_name(self, value):
        return validated_first_name(value)

    def validate_last_name(self, value):
        return validated_last_name(value)

    def validate_password(self, value):
        # Rules and "too common" here, so the error is shown together with
        # other fields' errors (validate() runs only when all fields are valid)
        password_validation.validate_password(value)
        return value

    def validate(self, attrs):
        # Same validators again, now with the user: adds "too similar to email"
        candidate = User(
            email=attrs["email"],
            first_name=attrs["first_name"],
            last_name=attrs["last_name"],
        )
        errors = {
            "password": password_rules_errors(attrs["password"], candidate),
            "password_confirm": passwords_mismatch_errors(attrs),
        }
        errors = {field: items for field, items in errors.items() if items}
        if errors:
            raise serializers.ValidationError(errors)

        # Only needed for the check above; the user is created by services.register
        attrs.pop("password_confirm")
        return attrs


class PasswordResetSerializer(serializers.Serializer):
    """Input of "forgot password": the email to send the link to."""

    email = serializers.EmailField(
        max_length=254,
        error_messages={
            **required_messages(_("Email is required")),
            "invalid": EMAIL_INVALID_MESSAGE,
            "max_length": EMAIL_INVALID_MESSAGE,
        },
    )


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Input of the reset page: uid and token from the link + the new password.

    Checked here: the rules that don't need the user. The link and
    "too similar to the email/name" are checked in services.reset_password,
    once the user is known: a bad password is reported before a bad link.
    """

    uid = serializers.CharField(error_messages=required_messages(_("uid is required")))
    token = serializers.CharField(
        error_messages=required_messages(_("token is required"))
    )
    password = new_password_field(_("Password is required"))
    password_confirm = new_password_field(_("Please confirm your password"))

    def validate_password(self, value):
        # Field level, so the errors come together with the other fields'
        password_validation.validate_password(value)
        return value

    def validate(self, attrs):
        errors = passwords_mismatch_errors(attrs)
        if errors:
            raise serializers.ValidationError({"password_confirm": errors})
        attrs.pop("password_confirm")
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    """Input of change password: the current password + the new one twice.

    The user is the logged-in one (request.user). All field errors come at
    once; "do not match" and "same as current" only when the fields are fine.
    """

    current_password = new_password_field(_("Enter your current password"))
    password = new_password_field(_("Password is required"))
    password_confirm = new_password_field(_("Please confirm your password"))

    def validate_current_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError(current_password_invalid_errors())
        return value

    def validate_password(self, value):
        # With the user: also "too similar to the email/name"
        errors = password_rules_errors(value, self.context["request"].user)
        if errors:
            raise serializers.ValidationError(errors)
        return value

    def validate(self, attrs):
        errors = {"password_confirm": passwords_mismatch_errors(attrs)}
        if attrs["password"] == attrs["current_password"]:
            errors["password"] = [
                ErrorDetail(
                    _("New password must differ from the current one"),
                    code="password_same_as_current",
                )
            ]
        errors = {field: items for field, items in errors.items() if items}
        if errors:
            raise serializers.ValidationError(errors)

        attrs.pop("password_confirm")
        return attrs
