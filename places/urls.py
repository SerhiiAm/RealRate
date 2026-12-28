from django.urls import path

from .views import (
    CityListView,
    EstablishmentDetailView,
    EstablishmentListView,
    EstablishmentReviewListView,
    ReviewDetailView,
)

app_name = "places"


urlpatterns = [
    path("cities/", CityListView.as_view(), name="city-list"),
    path("establishments/", EstablishmentListView.as_view(), name="establishment-list"),
    path(
        "establishments/<int:pk>/",
        EstablishmentDetailView.as_view(),
        name="establishment-detail",
    ),
    path(
        "establishments/<int:pk>/reviews/",
        EstablishmentReviewListView.as_view(),
        name="establishment-review-list",
    ),
    path("reviews/<int:pk>/", ReviewDetailView.as_view(), name="review-detail"),
]
