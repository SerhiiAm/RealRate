from django.db import transaction
from django.shortcuts import get_object_or_404

from .models import Review
from .selectors import public_establishments, public_reviews


def create_review(author, establishment_id, **fields):
    """Save a new review of an establishment from the public list"""
    establishment = get_object_or_404(public_establishments(), pk=establishment_id)
    return Review.objects.create(author=author, establishment=establishment, **fields)


def update_review(review, **fields):
    """Change the given fields of a review

    The review is read again under a lock: it could have been changed or
    deleted after the caller read it, and save() would bring it back.
    """
    with transaction.atomic():
        # of=("self",): lock only the review, not its author
        locked = get_object_or_404(
            public_reviews().select_for_update(of=("self",)), pk=review.pk
        )
        for name, value in fields.items():
            setattr(locked, name, value)
        locked.save()
    return locked


def delete_review(review):
    """Delete a review"""
    review.delete()
