from django.urls import path

from places.views import MyReviewListView

from .views import ChangePasswordView, MeView, PhotoView

app_name = "profile"

urlpatterns = [
    path("me/", MeView.as_view(), name="me"),
    path("me/photo/", PhotoView.as_view(), name="photo"),
    path("me/password/", ChangePasswordView.as_view(), name="change-password"),
    path("me/reviews/", MyReviewListView.as_view(), name="my-reviews"),
]
