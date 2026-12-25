from django.db.models import Avg, Count

from .models import Establishment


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
