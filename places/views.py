from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.permissions import AllowAny

from .models import City, Establishment
from .pagination import EstablishmentPagination
from .serializers import (
    CitySerializer,
    EstablishmentFilterSerializer,
    EstablishmentSerializer,
)

# Establishments of inactive cities are hidden from the public API
PUBLIC_ESTABLISHMENTS = (
    Establishment.objects.filter(city__is_active=True)
    .select_related("city")
    .prefetch_related("photos")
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

    queryset = PUBLIC_ESTABLISHMENTS
    serializer_class = EstablishmentSerializer
    pagination_class = EstablishmentPagination
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get_queryset(self):
        filters = EstablishmentFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        queryset = super().get_queryset()
        city = filters.validated_data.get("city")
        if city is not None:
            queryset = queryset.filter(city_id=city)
        establishment_type = filters.validated_data.get("type")
        if establishment_type is not None:
            queryset = queryset.filter(type=establishment_type)
        return queryset


class EstablishmentDetailView(generics.RetrieveAPIView):
    """Public details of an establishment"""

    queryset = PUBLIC_ESTABLISHMENTS
    serializer_class = EstablishmentSerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
