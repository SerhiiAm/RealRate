from rest_framework import generics
from rest_framework.permissions import AllowAny

from .models import City
from .serializers import CitySerializer


class CityListView(generics.ListAPIView):
    """Public list of all cities, including the inactive ones"""

    queryset = City.objects.all()
    serializer_class = CitySerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
