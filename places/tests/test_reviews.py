"""Rules of reviews outside the API: the database and the admin panel."""

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse

from places.models import Review
from places.tests.factories import make_establishment, make_review

pytestmark = pytest.mark.django_db


@pytest.fixture
def review(kyiv):
    author = get_user_model().objects.create_user("ivan@mail.com", "Str0ng-pass!")
    return make_review(make_establishment(kyiv), author, 3)


@pytest.mark.parametrize("value", [0, 6])
@pytest.mark.parametrize(
    "field",
    [
        "service_quality",
        "customer_service",
        "value_for_money",
        "comfort",
        "overall_rating",
    ],
)
def test_database_refuses_scores_outside_1_to_5(review, field, value):
    # update() skips the validators, so only the database can stop it
    with (
        pytest.raises(IntegrityError, match=f"review_{field}_1_to_5"),
        transaction.atomic(),
    ):
        Review.objects.filter(pk=review.pk).update(**{field: value})


@pytest.mark.parametrize("owner", ["author", "establishment"])
def test_reviews_are_deleted_with_their_author_or_establishment(review, owner):
    getattr(review, owner).delete()

    assert not Review.objects.exists()


def test_admin_cannot_add_or_change_reviews(admin_client, review):
    add_url = reverse("admin:places_review_add")
    change_url = reverse("admin:places_review_change", args=[review.pk])

    assert (
        admin_client.get(reverse("admin:places_review_changelist")).status_code == 200
    )
    assert admin_client.get(change_url).status_code == 200  # can look at it
    assert admin_client.get(add_url).status_code == 403
    response = admin_client.post(change_url, {"overall_rating": 5})
    assert response.status_code == 403
    review.refresh_from_db()
    assert review.overall_rating == 3


def test_admin_deletes_any_review(admin_client, review):
    url = reverse("admin:places_review_delete", args=[review.pk])

    response = admin_client.post(url, {"post": "yes"})

    assert response.status_code == 302
    assert not Review.objects.exists()
