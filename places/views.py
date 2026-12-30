from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.permissions import AllowAny, IsAuthenticatedOrReadOnly
from rest_framework.throttling import ScopedRateThrottle

from .models import City
from .pagination import EstablishmentPagination, ReviewPagination
from .permissions import IsAuthorOrReadOnly
from .selectors import (
    establishment_reviews,
    public_establishments,
    public_reviews,
    user_reviews,
)
from .serializers import (
    CitySerializer,
    EstablishmentFilterSerializer,
    EstablishmentSerializer,
    MyReviewSerializer,
    ReviewSerializer,
)
from .services import create_review, delete_review, update_review


class CityListView(generics.ListAPIView):
    """Public list of all cities, including the inactive ones"""

    queryset = City.objects.all()
    serializer_class = CitySerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()


@extend_schema(parameters=[EstablishmentFilterSerializer])
class EstablishmentListView(generics.ListAPIView):
    """Public list of establishments in active cities"""

    serializer_class = EstablishmentSerializer
    pagination_class = EstablishmentPagination
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get_queryset(self):
        filters = EstablishmentFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return public_establishments(
            city=filters.validated_data.get("city"),
            establishment_type=filters.validated_data.get("type"),
        )


class EstablishmentDetailView(generics.RetrieveAPIView):
    """Public details of an establishment"""

    serializer_class = EstablishmentSerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get_queryset(self):
        return public_establishments()


class EstablishmentReviewListView(generics.ListCreateAPIView):
    """Reviews of an establishment: anyone can read, logged-in users can add"""

    serializer_class = ReviewSerializer
    pagination_class = ReviewPagination
    permission_classes = (IsAuthenticatedOrReadOnly,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "reviews"

    # Reading is public: an old token must not give 401, and only adding
    # reviews is limited
    def get_authenticators(self):
        if self.request is not None and self.request.method == "GET":
            return ()
        return super().get_authenticators()

    def get_throttles(self):
        if self.request is not None and self.request.method == "GET":
            return ()
        return super().get_throttles()

    def get_queryset(self):
        return establishment_reviews(self.kwargs["pk"])

    def perform_create(self, serializer):
        serializer.instance = create_review(
            self.request.user, self.kwargs["pk"], **serializer.validated_data
        )


class ReviewDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Change or delete a review: only its author can do it"""

    serializer_class = ReviewSerializer
    permission_classes = (IsAuthenticatedOrReadOnly, IsAuthorOrReadOnly)
    http_method_names = ("patch", "delete", "options")

    def get_queryset(self):
        return public_reviews()

    def perform_update(self, serializer):
        serializer.instance = update_review(
            serializer.instance, **serializer.validated_data
        )

    def perform_destroy(self, instance):
        delete_review(instance)


class MyReviewListView(generics.ListAPIView):
    """Reviews written by the logged-in user, newest first"""

    serializer_class = MyReviewSerializer
    pagination_class = ReviewPagination

    def get_queryset(self):
        return user_reviews(self.request.user)
