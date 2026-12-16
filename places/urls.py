from django.urls import path

from .views import CityListView, EstablishmentListView

app_name = "places"


urlpatterns = [
    path("cities/", CityListView.as_view(), name="city-list"),
    path("establishments/", EstablishmentListView.as_view(), name="establishment-list"),
]
