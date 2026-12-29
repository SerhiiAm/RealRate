from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import services
from .serializers import (
    AuthResponseSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    MessageSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetSerializer,
    PhotoSerializer,
    ProfileSerializer,
    RefreshSerializer,
    RegisterSerializer,
    ResendVerificationSerializer,
    TokenPairSerializer,
    UserSerializer,
    VerifyEmailSerializer,
)
from .tokens import revoke_refresh_token, rotate_refresh_token

REGISTERED_MESSAGE = _("We have sent you an email to confirm your email address")
# Same answer whether the email is registered or not
RESEND_MESSAGE = _("If this email is registered, we have sent you an email")


def user_data(request, user):
    """User block; the request makes the photo URL full (http://host/media/...)."""
    return UserSerializer(user, context={"request": request}).data


def auth_response(request, user, tokens, status_code):
    """Response of login and email verification: user block + token pair."""
    return Response({"user": user_data(request, user), **tokens}, status=status_code)


def message_response(message, status_code):
    return Response({"message": str(message)}, status=status_code)


class PublicAuthViewMixin:
    """Settings for the auth endpoints that work without logging in."""

    permission_classes = (AllowAny,)
    # No authentication: an old or broken access token that the frontend
    # sends with every request must not block these endpoints
    authentication_classes = ()

    def get_authenticate_header(self, request):
        # Without authentication classes DRF turns 401 into 403;
        # returning the header keeps "invalid credentials/token" a 401
        return 'Bearer realm="api"'


class RegisterView(PublicAuthViewMixin, generics.CreateAPIView):
    """Register: the user gets an email with a confirmation link.

    No tokens here: the user is logged in after opening the link.
    """

    serializer_class = RegisterSerializer

    @extend_schema(responses={201: MessageSerializer})
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.register(**serializer.validated_data)

        return message_response(REGISTERED_MESSAGE, status.HTTP_201_CREATED)


class VerifyEmailView(PublicAuthViewMixin, generics.GenericAPIView):
    """Confirm the email with uid and token from the link and log in.

    The link works once and for 24 hours. Not limited by IP: the token
    is a signature, it can't be guessed by trying.
    """

    serializer_class = VerifyEmailSerializer

    @extend_schema(responses={200: AuthResponseSerializer})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user, tokens = services.verify_email(**serializer.validated_data)

        return auth_response(request, user, tokens, status.HTTP_200_OK)


class ResendVerificationView(PublicAuthViewMixin, generics.GenericAPIView):
    """Send the confirmation email again. Always the same answer."""

    serializer_class = ResendVerificationSerializer
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "verification_email"

    @extend_schema(responses={200: MessageSerializer})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.resend_verification_email(serializer.validated_data["email"])

        return message_response(RESEND_MESSAGE, status.HTTP_200_OK)


class PasswordResetView(PublicAuthViewMixin, generics.GenericAPIView):
    """Forgot password: send a reset link (works 1 hour) to the email.

    Always the same answer, registered or not.
    """

    serializer_class = PasswordResetSerializer
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "password_reset"

    @extend_schema(responses={200: MessageSerializer})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.request_password_reset(serializer.validated_data["email"])

        return message_response(RESEND_MESSAGE, status.HTTP_200_OK)


class PasswordResetConfirmView(PublicAuthViewMixin, generics.GenericAPIView):
    """Set a new password with uid and token from the reset link.

    All sessions of the user end; the user logs in with the new password.
    The link works once. Not limited by IP: the token can't be guessed.
    """

    serializer_class = PasswordResetConfirmSerializer

    @extend_schema(responses={204: None})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.reset_password(**serializer.validated_data)

        return Response(status=status.HTTP_204_NO_CONTENT)


class LoginView(PublicAuthViewMixin, generics.GenericAPIView):
    """Log in with email and password: user block + new token pair."""

    serializer_class = LoginSerializer
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    @extend_schema(responses={200: AuthResponseSerializer})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]

        tokens = services.log_in(user)

        return auth_response(request, user, tokens, status.HTTP_200_OK)


class RefreshView(PublicAuthViewMixin, generics.GenericAPIView):
    """Exchange a refresh token for a new pair; the old one stops working.

    Sending an already exchanged refresh token again ends all sessions
    of the user (it means the token was stolen).
    """

    serializer_class = RefreshSerializer

    @extend_schema(responses={200: TokenPairSerializer})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        pair = rotate_refresh_token(serializer.validated_data["refresh"])

        return Response(pair, status=status.HTTP_200_OK)


class LogoutView(PublicAuthViewMixin, generics.GenericAPIView):
    """Log out of this session: the refresh token stops working.

    No access token needed (it may already be expired). The access token
    can't be revoked and stays valid until it expires (max 15 minutes),
    so the frontend must delete both tokens. Calling it again returns 204 too.

    An already exchanged refresh token ends all sessions of the user (it
    means the token was stolen); the answer is still 204.
    """

    serializer_class = RefreshSerializer

    @extend_schema(responses={204: None})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        revoke_refresh_token(serializer.validated_data["refresh"])

        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.GenericAPIView):
    """My profile: view it (GET) and change the first or last name (PATCH).

    Needs the access token. Email and role can't be changed here.
    """

    serializer_class = ProfileSerializer

    @extend_schema(responses={200: UserSerializer})
    def get(self, request, *args, **kwargs):
        return Response(user_data(request, request.user), status=status.HTTP_200_OK)

    @extend_schema(responses={200: UserSerializer})
    def patch(self, request, *args, **kwargs):
        # partial: only the sent fields are checked and changed
        serializer = self.get_serializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        services.update_profile(request.user, **serializer.validated_data)

        return Response(user_data(request, request.user), status=status.HTTP_200_OK)


class PhotoView(generics.GenericAPIView):
    """My profile photo: upload or replace it (PUT), remove it (DELETE).

    PUT takes multipart/form-data with the file in `photo`: JPEG, PNG or
    WebP, at most 5 MB. It is saved shrunk to fit 512x512, as JPEG, without
    EXIF (no GPS location). Both answer with the updated user block; DELETE
    without a photo is not an error. At most 20 requests per hour per user.
    """

    serializer_class = PhotoSerializer
    parser_classes = (MultiPartParser,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "profile_photo"

    @extend_schema(
        request={"multipart/form-data": PhotoSerializer},
        responses={200: UserSerializer},
    )
    def put(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.set_photo(request.user, serializer.validated_data["photo"])

        return Response(user_data(request, request.user), status=status.HTTP_200_OK)

    @extend_schema(request=None, responses={200: UserSerializer})
    def delete(self, request, *args, **kwargs):
        services.remove_photo(request.user)

        return Response(user_data(request, request.user), status=status.HTTP_200_OK)


class ChangePasswordView(generics.GenericAPIView):
    """Change my password: the current one + the new one twice.

    Other devices are logged out (their refresh tokens stop working; access
    tokens work until they expire, max 15 minutes). This device gets a new
    token pair in the answer and must store it instead of the old one.
    At most 10 requests per hour per user (guessing the current password).
    """

    serializer_class = ChangePasswordSerializer
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "change_password"

    @extend_schema(responses={200: TokenPairSerializer})
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        tokens = services.change_password(request.user, **serializer.validated_data)

        return Response(tokens, status=status.HTTP_200_OK)
