from django.shortcuts import get_object_or_404

from .models import Review
from .selectors import public_establishments


def create_review(author, establishment_id, **fields):
    """Save a new review of an establishment from the public list"""
    establishment = get_object_or_404(public_establishments(), pk=establishment_id)
    return Review.objects.create(author=author, establishment=establishment, **fields)
