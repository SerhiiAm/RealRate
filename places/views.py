from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.permissions import AllowAny

from .models import City
from .pagination import EstablishmentPagination, ReviewPagination
from .selectors import establishment_reviews, public_establishments
from .serializers import (
    CitySerializer,
    EstablishmentFilterSerializer,
    EstablishmentSerializer,
    ReviewSerializer,
)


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


class EstablishmentReviewListView(generics.ListAPIView):
    """Public list of reviews of an establishment"""

    serializer_class = ReviewSerializer
    pagination_class = ReviewPagination
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get_queryset(self):
        return establishment_reviews(self.kwargs["pk"])
