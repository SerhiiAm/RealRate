from django.shortcuts import get_object_or_404

from .models import Review
from .selectors import public_establishments


def create_review(author, establishment_id, **fields):
    """Save a new review of an establishment from the public list"""
    establishment = get_object_or_404(public_establishments(), pk=establishment_id)
    return Review.objects.create(author=author, establishment=establishment, **fields)


def update_review(review, **fields):
    """Change the given fields of a review"""
    for name, value in fields.items():
        setattr(review, name, value)
    review.save()
    return review


def delete_review(review):
    """Delete a review"""
    review.delete()
