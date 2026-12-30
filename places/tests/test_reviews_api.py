import re
import threading
import time
from datetime import UTC, datetime

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import connection
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from places.models import City, Review
from places.services import update_review
from places.tests.factories import image_bytes, make_establishment, make_review
from users.tests.errors import error, invalid_input

pytestmark = pytest.mark.django_db

SCORES = {
    "service_quality": 1,
    "customer_service": 2,
    "value_for_money": 3,
    "comfort": 4,
    "overall_rating": 5,
}
NEW_REVIEW = {**SCORES, "description": "Смачна кава"}
MY_REVIEWS_URL = "/api/users/me/reviews/"
AUTHOR_PHOTO_URL = re.compile(r"http://testserver/media/users/photos/[0-9a-f]{32}\.jpg")

NOT_FOUND = error("not_found", "Не знайдено.")
NOT_AUTHENTICATED = error("not_authenticated", "Потрібно увійти в акаунт")
TOKEN_NOT_VALID = error("token_not_valid", "Токен недійсний або прострочений")
PERMISSION_DENIED = error("permission_denied", "У вас нема дозволу робити цю дію.")
REQUIRED = ("required", "Це поле обов'язкове.")
NULL = ("required", "Це поле не може бути null.")
NOT_INTEGER = ("invalid", "Необхідне цілочисельне значення.")
TOO_SMALL = ("min_value", "Переконайтесь, що значення більше або дорівнює 1.")
TOO_BIG = ("max_value", "Переконайтесь, що значення менше або дорівнює 5.")
TOO_LONG = (
    "max_length",
    "Переконайтесь, що кількість символів в цьому полі не перевищує 2000.",
)


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    # The limit of new reviews is stored in the cache: start with zero tries
    cache.clear()


def make_user(email, **fields):
    return get_user_model().objects.create_user(
        email, "Str0ng-pass!", email_verified=True, **fields
    )


@pytest.fixture
def author():
    return make_user("ivan@mail.com", first_name="Іван", last_name="Франко")


@pytest.fixture
def other_user():
    return make_user("olha@mail.com", first_name="Ольга")


@pytest.fixture
def establishment(kyiv):
    return make_establishment(kyiv)


@pytest.fixture
def review(establishment, author):
    return make_review(establishment, author, 3, description="Було добре")


def list_url(establishment_id):
    return f"/api/places/establishments/{establishment_id}/reviews/"


def detail_url(review_id):
    return f"/api/places/reviews/{review_id}/"


def client_of(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


def broken_token_client():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer broken")
    return client


def add(client, establishment, data=NEW_REVIEW):
    return client.post(list_url(establishment.pk), data, format="json")


def shown_ids(client, establishment):
    body = client.get(list_url(establishment.pk)).json()
    return [item["id"] for item in body["results"]]


def saved(review):
    """All columns of the review as they are in the database now."""
    return Review.objects.filter(pk=review.pk).values().get()


# --- reading ---


def test_guest_reads_reviews(establishment, author):
    author.photo.save("photo.jpg", ContentFile(image_bytes()))
    review = Review.objects.create(
        establishment=establishment, author=author, **NEW_REVIEW
    )

    response = APIClient().get(list_url(establishment.pk))

    assert response.status_code == 200
    body = response.json()
    shown = body["results"][0]
    # The exact body: the author's email must never appear here
    assert body == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "id": review.pk,
                "author": {
                    "id": author.pk,
                    "first_name": "Іван",
                    "last_name": "Франко",
                    "photo": shown["author"]["photo"],
                },
                "service_quality": 1,
                "customer_service": 2,
                "value_for_money": 3,
                "comfort": 4,
                "overall_rating": 5,
                "description": "Смачна кава",
                "created_at": shown["created_at"],
                "updated_at": shown["updated_at"],
            }
        ],
    }
    assert AUTHOR_PHOTO_URL.fullmatch(shown["author"]["photo"])
    assert parse_datetime(shown["created_at"]) == review.created_at
    assert parse_datetime(shown["updated_at"]) == review.updated_at


def test_establishment_without_reviews_has_an_empty_list(establishment):
    response = APIClient().get(list_url(establishment.pk))

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_only_reviews_of_this_establishment_are_shown(kyiv, review, author):
    neighbour = make_establishment(kyiv, name="Сусід")
    make_review(neighbour, author, 5)

    assert shown_ids(APIClient(), review.establishment) == [review.pk]


def test_newest_reviews_come_first(establishment, author):
    old, new, new_twin = (make_review(establishment, author, 5) for _ in range(3))
    # The dates go against the ids, and two reviews have the same date
    Review.objects.filter(pk=old.pk).update(created_at=datetime(2026, 3, 1, tzinfo=UTC))
    Review.objects.filter(pk__in=[new.pk, new_twin.pk]).update(
        created_at=datetime(2026, 2, 1, tzinfo=UTC)
    )

    assert shown_ids(APIClient(), establishment) == [old.pk, new_twin.pk, new.pk]


def test_list_has_pages_of_20(establishment, author):
    oldest = make_review(establishment, author, 5)
    for _ in range(20):
        make_review(establishment, author, 5)
    client = APIClient()

    first = client.get(list_url(establishment.pk)).json()
    second = client.get(first["next"]).json()

    assert first["count"] == 21
    assert len(first["results"]) == 20
    assert [item["id"] for item in second["results"]] == [oldest.pk]
    assert second["next"] is None


def test_broken_token_does_not_block_reading(review):
    response = broken_token_client().get(list_url(review.establishment_id))

    assert response.status_code == 200
    assert response.json()["count"] == 1


def test_number_of_queries_does_not_depend_on_reviews(
    establishment, django_assert_num_queries
):
    for number in range(5):
        make_review(establishment, make_user(f"user{number}@mail.com"), 5)

    # establishment + its photos + count + reviews with their authors
    with django_assert_num_queries(4):
        response = APIClient().get(list_url(establishment.pk))

    assert response.json()["count"] == 5


# --- adding ---


def test_logged_in_user_adds_a_review(establishment, author):
    client = client_of(author)

    response = add(client, establishment)

    assert response.status_code == 201
    review = Review.objects.get()
    assert review.author == author
    assert review.establishment == establishment
    assert {name: getattr(review, name) for name in NEW_REVIEW} == NEW_REVIEW
    # The answer is the review as everyone sees it in the list
    listed = client.get(list_url(establishment.pk)).json()["results"]
    assert listed == [response.json()]


@pytest.mark.parametrize(
    ("make_client", "expected"),
    [
        (APIClient, NOT_AUTHENTICATED),
        (broken_token_client, TOKEN_NOT_VALID),
    ],
    ids=["guest", "broken-token"],
)
def test_adding_needs_a_login(establishment, make_client, expected):
    response = add(make_client(), establishment)

    assert response.status_code == 401
    assert response.json() == expected
    assert not Review.objects.exists()


def test_author_and_establishment_from_the_body_are_ignored(
    kyiv, establishment, author, other_user
):
    neighbour = make_establishment(kyiv, name="Сусід")
    data = {
        **NEW_REVIEW,
        "author": other_user.pk,
        "establishment": neighbour.pk,
        "created_at": "2000-01-01T00:00:00Z",
    }

    response = add(client_of(author), establishment, data)

    assert response.status_code == 201
    review = Review.objects.get()
    assert review.author == author
    assert review.establishment == establishment
    assert review.created_at.year != 2000


def test_user_can_add_several_reviews_of_one_establishment(establishment, author):
    client = client_of(author)

    assert add(client, establishment).status_code == 201
    assert add(client, establishment).status_code == 201
    assert Review.objects.count() == 2


def test_new_review_changes_the_rating(review, other_user):
    add(client_of(other_user), review.establishment)

    url = f"/api/places/establishments/{review.establishment_id}/"
    body = APIClient().get(url).json()

    assert (body["rating"], body["reviews_count"]) == (4.0, 2)


# --- checking the data ---


def test_all_scores_are_required_and_the_text_is_not(establishment, author):
    client = client_of(author)

    empty = add(client, establishment, {})
    without_text = add(client, establishment, SCORES)

    assert empty.status_code == 400
    assert empty.json() == invalid_input({score: [REQUIRED] for score in SCORES})
    assert without_text.status_code == 201
    assert without_text.json()["description"] == ""


@pytest.mark.parametrize("field", SCORES)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, TOO_SMALL),
        (6, TOO_BIG),
        (4.5, NOT_INTEGER),
        (None, NULL),
    ],
    ids=["0", "6", "fraction", "null"],
)
def test_wrong_score_is_an_error(establishment, author, field, value, expected):
    response = add(client_of(author), establishment, {**NEW_REVIEW, field: value})

    assert response.status_code == 400
    assert response.json() == invalid_input({field: [expected]})
    assert not Review.objects.exists()


@pytest.mark.parametrize("value", [1, 5])
def test_lowest_and_highest_scores_are_accepted(establishment, author, value):
    response = add(client_of(author), establishment, dict.fromkeys(SCORES, value))

    assert response.status_code == 201


def test_text_has_at_most_2000_characters(establishment, author):
    client = client_of(author)

    longest = add(client, establishment, {**SCORES, "description": "я" * 2000})
    too_long = add(client, establishment, {**SCORES, "description": "я" * 2001})

    assert longest.status_code == 201
    assert too_long.status_code == 400
    assert too_long.json() == invalid_input({"description": [TOO_LONG]})


# --- limit of new reviews ---


def test_user_adds_at_most_5_reviews_an_hour(establishment, author, other_user):
    client = client_of(author)
    for _ in range(5):
        assert add(client, establishment).status_code == 201

    response = add(client, establishment)

    assert response.status_code == 429
    assert response.json() == error("throttled", "Забагато запитів, спробуйте пізніше")
    assert Review.objects.count() == 5
    # Everyone has their own limit
    assert add(client_of(other_user), establishment).status_code == 201


def test_only_adding_is_limited(review, author):
    client = client_of(author)
    for _ in range(6):
        assert client.get(list_url(review.establishment_id)).status_code == 200
        patched = client.patch(detail_url(review.pk), {"comfort": 2}, format="json")
        assert patched.status_code == 200

    assert add(client, review.establishment).status_code == 201


# --- editing ---


def test_author_changes_only_the_sent_fields(review, author):
    before = saved(review)

    response = client_of(author).patch(
        detail_url(review.pk), {"overall_rating": 5}, format="json"
    )

    assert response.status_code == 200
    after = saved(review)
    assert after["updated_at"] > before["updated_at"]
    assert after == {
        **before,
        "overall_rating": 5,
        "updated_at": after["updated_at"],
    }
    listed = APIClient().get(list_url(review.establishment_id)).json()["results"]
    assert listed == [response.json()]


def test_author_and_establishment_of_a_review_never_change(
    kyiv, review, author, other_user
):
    neighbour = make_establishment(kyiv, name="Сусід")
    data = {"author": other_user.pk, "establishment": neighbour.pk}

    response = client_of(author).patch(detail_url(review.pk), data, format="json")

    assert response.status_code == 200
    after = saved(review)
    assert after["author_id"] == author.pk
    assert after["establishment_id"] == review.establishment_id


def test_edit_with_a_wrong_score_changes_nothing(review, author):
    before = saved(review)

    response = client_of(author).patch(
        detail_url(review.pk), {"comfort": 6, "description": "Нове"}, format="json"
    )

    assert response.status_code == 400
    assert response.json() == invalid_input({"comfort": [TOO_BIG]})
    assert saved(review) == before


# --- editing at the same time as another request ---


@pytest.fixture
def race_review(transactional_db):
    # Not the kyiv fixture: tests with real transactions empty the database,
    # so the cities from the migration may be gone
    city, _ = City.objects.get_or_create(name="Київ")
    return make_review(make_establishment(city), make_user("ivan@mail.com"), 3)


@pytest.fixture
def saving(monkeypatch):
    """Makes saving a review slow; the event is set when a save has begun."""
    begun = threading.Event()
    original = Review.save

    def slow_save(self, *args, **kwargs):
        begun.set()
        time.sleep(0.3)
        original(self, *args, **kwargs)

    monkeypatch.setattr(Review, "save", slow_save)
    return begun


def patch_in_thread(review, data, answers):
    def worker():
        try:
            client = client_of(review.author)
            response = client.patch(detail_url(review.pk), data, format="json")
            answers.append(response)
        finally:
            connection.close()

    thread = threading.Thread(target=worker)
    thread.start()
    return thread


def test_two_edits_at_once_are_both_saved(race_review, saving):
    answers = []
    first = patch_in_thread(race_review, {"comfort": 5}, answers)
    assert saving.wait(timeout=5)
    second = patch_in_thread(race_review, {"description": "Нове"}, answers)
    first.join()
    second.join()

    assert [response.status_code for response in answers] == [200, 200]
    race_review.refresh_from_db()
    assert race_review.comfort == 5
    assert race_review.description == "Нове"
    # The second answer already shows the change of the first one
    assert answers[1].json()["comfort"] == 5


def test_review_deleted_during_an_edit_stays_deleted(race_review, saving):
    answers = []
    edit = patch_in_thread(race_review, {"comfort": 5}, answers)
    assert saving.wait(timeout=5)
    deleted = client_of(race_review.author).delete(detail_url(race_review.pk))
    edit.join()

    assert answers[0].status_code == 200
    assert deleted.status_code == 204
    assert not Review.objects.exists()


def test_edit_of_a_just_deleted_review_is_not_found(review, author, monkeypatch):
    # Deleted after the view has found the review and before it is changed
    def delete_first(review, **fields):
        Review.objects.filter(pk=review.pk).delete()
        return update_review(review, **fields)

    monkeypatch.setattr("places.views.update_review", delete_first)

    response = client_of(author).patch(
        detail_url(review.pk), {"comfort": 5}, format="json"
    )

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert not Review.objects.exists()


# --- deleting ---


def test_author_deletes_only_this_review(review, author):
    another = make_review(review.establishment, author, 4)

    response = client_of(author).delete(detail_url(review.pk))

    assert response.status_code == 204
    assert list(Review.objects.all()) == [another]


# --- who can edit and delete ---


@pytest.mark.parametrize("method", ["patch", "delete"])
@pytest.mark.parametrize(
    ("make_client", "expected"),
    [
        (APIClient, NOT_AUTHENTICATED),
        (broken_token_client, TOKEN_NOT_VALID),
    ],
    ids=["guest", "broken-token"],
)
def test_editing_and_deleting_need_a_login(review, method, make_client, expected):
    before = saved(review)

    response = getattr(make_client(), method)(
        detail_url(review.pk), {"comfort": 5}, format="json"
    )

    assert response.status_code == 401
    assert response.json() == expected
    assert saved(review) == before


@pytest.mark.parametrize("method", ["patch", "delete"])
def test_guest_must_log_in_even_if_the_review_does_not_exist(method):
    # 401 and not 404: the login is checked before the review is searched
    response = getattr(APIClient(), method)(detail_url(999999))

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


@pytest.mark.parametrize("method", ["patch", "delete"])
@pytest.mark.parametrize("is_admin", [False, True], ids=["user", "admin"])
def test_nobody_else_edits_or_deletes_a_review(review, method, is_admin):
    # Admins delete reviews in the admin panel, not through the API
    if is_admin:
        stranger = get_user_model().objects.create_superuser(
            "admin@mail.com", "Str0ng-pass!"
        )
    else:
        stranger = make_user("stranger@mail.com")
    before = saved(review)

    response = getattr(client_of(stranger), method)(
        detail_url(review.pk), {"comfort": 5}, format="json"
    )

    assert response.status_code == 403
    assert response.json() == PERMISSION_DENIED
    assert saved(review) == before


@pytest.mark.parametrize("method", ["get", "put"])
def test_one_review_has_no_get_and_no_put(review, author, method):
    response = getattr(client_of(author), method)(
        detail_url(review.pk), NEW_REVIEW, format="json"
    )

    assert response.status_code == 405


# --- not found ---


def test_unknown_establishment_or_review_is_not_found(author):
    client = client_of(author)

    responses = [
        client.get(list_url(999999)),
        client.post(list_url(999999), NEW_REVIEW, format="json"),
        client.patch(detail_url(999999), {"comfort": 5}, format="json"),
        client.delete(detail_url(999999)),
    ]

    assert [response.status_code for response in responses] == [404] * 4
    assert [response.json() for response in responses] == [NOT_FOUND] * 4


def test_reviews_of_a_switched_off_city_are_hidden(donetsk, author):
    review = make_review(make_establishment(donetsk), author, 3)
    before = saved(review)
    client = client_of(author)

    responses = [
        client.get(list_url(review.establishment_id)),
        add(client, review.establishment),
        client.patch(detail_url(review.pk), {"comfort": 5}, format="json"),
        client.delete(detail_url(review.pk)),
    ]

    assert [response.status_code for response in responses] == [404] * 4
    assert [response.json() for response in responses] == [NOT_FOUND] * 4
    # Hidden, but nothing is lost: the review is back with the city
    assert Review.objects.count() == 1
    assert saved(review) == before
    donetsk.is_active = True
    donetsk.save()
    assert shown_ids(APIClient(), review.establishment) == [review.pk]


# --- my reviews ---


def test_user_sees_their_review_with_its_establishment(establishment, kyiv, author):
    review = Review.objects.create(
        establishment=establishment, author=author, **NEW_REVIEW
    )

    response = client_of(author).get(MY_REVIEWS_URL)

    assert response.status_code == 200
    body = response.json()
    shown = body["results"][0]
    assert body == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "id": review.pk,
                "establishment": {
                    "id": establishment.pk,
                    "name": "Кавʼярня",
                    "city": {"id": kyiv.pk, "name": "Київ", "is_active": True},
                    "address": "вул. Хрещатик, 1",
                },
                "service_quality": 1,
                "customer_service": 2,
                "value_for_money": 3,
                "comfort": 4,
                "overall_rating": 5,
                "description": "Смачна кава",
                "created_at": shown["created_at"],
                "updated_at": shown["updated_at"],
            }
        ],
    }
    assert parse_datetime(shown["created_at"]) == review.created_at
    assert parse_datetime(shown["updated_at"]) == review.updated_at


def test_my_reviews_are_only_mine_and_newest_first(kyiv, review, author, other_user):
    neighbour = make_establishment(kyiv, name="Сусід")
    newer = make_review(neighbour, author, 5)
    make_review(neighbour, other_user, 5)

    body = client_of(author).get(MY_REVIEWS_URL).json()

    assert [item["id"] for item in body["results"]] == [newer.pk, review.pk]


def test_user_without_reviews_has_an_empty_list(review, other_user):
    response = client_of(other_user).get(MY_REVIEWS_URL)

    assert response.status_code == 200
    assert response.json() == {
        "count": 0,
        "next": None,
        "previous": None,
        "results": [],
    }


@pytest.mark.parametrize(
    ("make_client", "expected"),
    [
        (APIClient, NOT_AUTHENTICATED),
        (broken_token_client, TOKEN_NOT_VALID),
    ],
    ids=["guest", "broken-token"],
)
def test_my_reviews_need_a_login(review, make_client, expected):
    response = make_client().get(MY_REVIEWS_URL)

    assert response.status_code == 401
    assert response.json() == expected


def test_my_reviews_have_pages_of_20(establishment, author):
    oldest = make_review(establishment, author, 5)
    for _ in range(20):
        make_review(establishment, author, 5)
    client = client_of(author)

    first = client.get(MY_REVIEWS_URL).json()
    second = client.get(first["next"]).json()

    assert first["count"] == 21
    assert len(first["results"]) == 20
    assert [item["id"] for item in second["results"]] == [oldest.pk]


def test_my_reviews_of_a_switched_off_city_are_hidden(donetsk, review, author):
    hidden = make_review(make_establishment(donetsk), author, 5)
    client = client_of(author)

    body = client.get(MY_REVIEWS_URL).json()

    assert [item["id"] for item in body["results"]] == [review.pk]
    # The review is back when the city is switched on again
    donetsk.is_active = True
    donetsk.save()
    body = client.get(MY_REVIEWS_URL).json()
    assert [item["id"] for item in body["results"]] == [hidden.pk, review.pk]


def test_number_of_queries_does_not_depend_on_my_reviews(
    kyiv, author, django_assert_num_queries
):
    for number in range(5):
        make_review(make_establishment(kyiv, name=f"Заклад {number}"), author, 5)
    client = client_of(author)

    # user of the token + count + reviews with their establishments and cities
    with django_assert_num_queries(3):
        response = client.get(MY_REVIEWS_URL)

    assert response.json()["count"] == 5
