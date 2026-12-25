import re

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from rest_framework.test import APIClient

from places.models import EstablishmentPhoto
from places.tests.factories import image_bytes, make_establishment, make_review
from users.tests.errors import error, invalid_input

pytestmark = pytest.mark.django_db

LIST_URL = "/api/places/establishments/"
PHOTO_URL = re.compile(
    r"http://testserver/media/establishments/photos/[0-9a-f]{32}\.jpg"
)
NOT_FOUND = error("not_found", "Не знайдено.")


def detail_url(establishment):
    return f"{LIST_URL}{establishment.pk}/"


def add_photo(establishment):
    return EstablishmentPhoto.objects.create(
        establishment=establishment, image=ContentFile(image_bytes(), name="photo.jpg")
    )


def names(response):
    return names_of(response.json())


def names_of(body):
    return [item["name"] for item in body["results"]]


# --- what one establishment looks like ---


def test_detail_shows_all_fields_city_and_photo_links(kyiv):
    establishment = make_establishment(
        kyiv,
        name="Готель Дніпро",
        type="hotel",
        address="вул. Хрещатик, 1",
        description="Біля метро",
        phone="+380441234567",
        website="https://dnipro.example.com",
    )
    first, second = add_photo(establishment), add_photo(establishment)

    response = APIClient().get(detail_url(establishment))

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "id": establishment.pk,
        "name": "Готель Дніпро",
        "type": "hotel",
        "city": {"id": kyiv.pk, "name": "Київ", "is_active": True},
        "address": "вул. Хрещатик, 1",
        "description": "Біля метро",
        "phone": "+380441234567",
        "website": "https://dnipro.example.com",
        "rating": None,
        "reviews_count": 0,
        "photos": body["photos"],
    }
    assert [photo["id"] for photo in body["photos"]] == [first.pk, second.pk]
    for photo, saved in zip(body["photos"], (first, second), strict=True):
        assert PHOTO_URL.fullmatch(photo["image"])
        assert photo["image"].endswith(saved.image.name)


def test_establishment_without_photos_has_an_empty_list(kyiv):
    establishment = make_establishment(kyiv)

    assert APIClient().get(detail_url(establishment)).json()["photos"] == []


def test_list_shows_establishments_like_the_detail(kyiv):
    establishment = make_establishment(kyiv)
    add_photo(establishment)
    client = APIClient()

    listed = client.get(LIST_URL).json()

    assert listed["count"] == 1
    assert listed["results"] == [client.get(detail_url(establishment)).json()]


# --- switched-off city ---


def test_establishments_of_a_switched_off_city_are_hidden(kyiv, donetsk):
    make_establishment(kyiv, name="Відкритий")
    hidden = make_establishment(donetsk, name="Прихований")
    client = APIClient()

    response = client.get(LIST_URL)

    assert names(response) == ["Відкритий"]
    assert response.json()["count"] == 1
    assert client.get(f"{LIST_URL}?city={donetsk.pk}").json()["results"] == []
    detail = client.get(detail_url(hidden))
    assert detail.status_code == 404
    assert detail.json() == NOT_FOUND


def test_establishment_comes_back_when_the_city_is_switched_on(donetsk):
    establishment = make_establishment(donetsk)
    donetsk.is_active = True
    donetsk.save()

    assert APIClient().get(detail_url(establishment)).status_code == 200


def test_unknown_establishment_is_not_found():
    response = APIClient().get(f"{LIST_URL}999999/")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


# --- filters ---


@pytest.fixture
def places(kyiv, lviv):
    make_establishment(kyiv, name="Київський готель", type="hotel")
    make_establishment(kyiv, name="Київське кафе", type="restaurant_cafe")
    make_establishment(lviv, name="Львівський готель", type="hotel")


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", ["Київське кафе", "Київський готель", "Львівський готель"]),
        ("?city={kyiv}", ["Київське кафе", "Київський готель"]),
        ("?type=hotel", ["Київський готель", "Львівський готель"]),
        ("?city={kyiv}&type=hotel", ["Київський готель"]),
        ("?city={lviv}&type=restaurant_cafe", []),
        # An empty value means "no filter"
        ("?city=&type=", ["Київське кафе", "Київський готель", "Львівський готель"]),
        # A city that doesn't exist is not an error: just nothing there
        ("?city=999999", []),
    ],
    ids=["none", "city", "type", "both", "nothing-matches", "empty", "unknown-city"],
)
def test_filters(places, kyiv, lviv, query, expected):
    response = APIClient().get(LIST_URL + query.format(kyiv=kyiv.pk, lviv=lviv.pk))

    assert response.status_code == 200
    assert names(response) == expected


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("?city=abc", {"city": [("invalid", "Необхідне цілочисельне значення.")]}),
        ("?city=1.5", {"city": [("invalid", "Необхідне цілочисельне значення.")]}),
        ("?type=abc", {"type": [("invalid_choice", '"abc" не є коректним вибором.')]}),
    ],
    ids=["city-text", "city-fraction", "unknown-type"],
)
def test_bad_filter_value_is_an_error(query, errors):
    response = APIClient().get(LIST_URL + query)

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)


# --- order and pages ---


def test_sorted_by_name_then_by_id(kyiv, lviv):
    # Same name in two cities: the one added first comes first, so pages
    # never swap them between two requests
    first_twin = make_establishment(lviv, name="Аптека")
    make_establishment(kyiv, name="Ятка")
    second_twin = make_establishment(kyiv, name="Аптека")

    results = APIClient().get(LIST_URL).json()["results"]

    assert [item["id"] for item in results[:2]] == [first_twin.pk, second_twin.pk]
    assert results[2]["name"] == "Ятка"


def test_list_has_pages_of_20(kyiv):
    for number in range(21):
        make_establishment(kyiv, name=f"Заклад {number:02}")
    client = APIClient()

    first = client.get(LIST_URL).json()
    second = client.get(first["next"]).json()

    assert first["count"] == 21
    assert len(first["results"]) == 20
    assert first["previous"] is None
    assert names_of(second) == ["Заклад 20"]
    assert second["next"] is None
    assert second["count"] == 21


def test_next_page_keeps_the_filters(kyiv, lviv):
    for number in range(21):
        make_establishment(kyiv, name=f"Готель {number:02}", type="hotel")
    make_establishment(kyiv, name="Кафе", type="restaurant_cafe")
    make_establishment(lviv, name="Готель у Львові", type="hotel")
    client = APIClient()

    first = client.get(f"{LIST_URL}?city={kyiv.pk}&type=hotel").json()
    second = client.get(first["next"]).json()

    assert first["count"] == 21
    assert names_of(second) == ["Готель 20"]


@pytest.mark.parametrize("page", ["2", "abc"])
def test_page_that_does_not_exist_is_not_found(kyiv, page):
    make_establishment(kyiv)

    response = APIClient().get(f"{LIST_URL}?page={page}")

    assert response.status_code == 404
    assert response.json() == error("not_found", "Недійсна сторінка.")


# --- rating ---


@pytest.fixture
def author():
    return get_user_model().objects.create_user(
        email="author@example.com", password="Str0ng-pass-123"
    )


@pytest.mark.parametrize(
    ("scores", "rating"),
    [
        ([5, 4, 4], 4.3),
        ([5, 4, 4, 4], 4.3),
        ([5] * 11 + [4], 4.9),
    ],
    ids=["rounded_down", "half_goes_up", "more_than_9_reviews"],
)
def test_rating_is_the_average_overall_rating(kyiv, author, scores, rating):
    establishment = make_establishment(kyiv)
    for score in scores:
        make_review(establishment, author, score)

    body = APIClient().get(detail_url(establishment)).json()

    assert body["rating"] == rating
    assert body["reviews_count"] == len(scores)
    assert isinstance(body["reviews_count"], int)


def test_list_shows_each_establishment_its_own_rating(kyiv, author):
    good = make_establishment(kyiv, name="А")
    bad = make_establishment(kyiv, name="Б")
    make_establishment(kyiv, name="В")
    add_photo(good)
    add_photo(good)
    make_review(good, author, 5)
    make_review(good, author, 4)
    make_review(bad, author, 1)

    results = APIClient().get(LIST_URL).json()["results"]

    assert [(item["rating"], item["reviews_count"]) for item in results] == [
        (4.5, 2),
        (1.0, 1),
        (None, 0),
    ]


# --- database queries ---


def test_list_uses_3_queries_however_many_establishments(
    kyiv, lviv, django_assert_num_queries
):
    # count + establishments with their cities + photos of all of them
    for number in range(5):
        establishment = make_establishment(
            kyiv if number % 2 else lviv, name=f"Заклад {number}"
        )
        add_photo(establishment)
    client = APIClient()

    with django_assert_num_queries(3):
        response = client.get(LIST_URL)

    assert response.json()["count"] == 5


def test_detail_uses_2_queries(kyiv, django_assert_num_queries):
    establishment = make_establishment(kyiv)
    add_photo(establishment)
    client = APIClient()

    with django_assert_num_queries(2):
        assert client.get(detail_url(establishment)).status_code == 200


# --- access ---


def test_broken_token_does_not_block_establishments(kyiv):
    establishment = make_establishment(kyiv)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer broken")

    assert client.get(LIST_URL).status_code == 200
    assert client.get(detail_url(establishment)).status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_establishments_are_read_only(kyiv, method):
    establishment = make_establishment(kyiv)
    client = APIClient()

    assert getattr(client, method)(LIST_URL).status_code == 405
    assert getattr(client, method)(detail_url(establishment)).status_code == 405
    establishment.refresh_from_db()  # still there, not deleted
