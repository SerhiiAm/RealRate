from django.db.models import Avg, Count
from django.shortcuts import get_object_or_404

from .models import Establishment, Review


def public_establishments(city=None, establishment_type=None):
    """Establishments for the public API: those of inactive cities are hidden"""
    queryset = (
        Establishment.objects.filter(city__is_active=True)
        .select_related("city")
        .prefetch_related("photos")
        .annotate(
            rating=Avg("reviews__overall_rating"),
            reviews_count=Count("reviews"),
        )
        .order_by("name", "id")
    )
    if city is not None:
        queryset = queryset.filter(city_id=city)
    if establishment_type is not None:
        queryset = queryset.filter(type=establishment_type)
    return queryset


def establishment_reviews(establishment_id):
    """Reviews of one establishment, newest first"""
    get_object_or_404(public_establishments(), pk=establishment_id)
    return Review.objects.filter(establishment_id=establishment_id).select_related(
        "author"
    )


def public_reviews():
    """Reviews for the public API: those of inactive cities are hidden"""
    return Review.objects.filter(establishment__city__is_active=True).select_related(
        "author",
    )


def user_reviews(user):
    """Reviews written by this user, newest first"""
    return public_reviews().filter(author=user).select_related("establishment__city")
