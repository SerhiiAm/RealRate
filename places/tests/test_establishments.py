import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.urls import reverse

from places.models import Establishment
from places.tests.factories import make_establishment

pytestmark = pytest.mark.django_db

INACTIVE_CITY = "Обране місто неактивне. Оберіть інше місто."
DUPLICATE = "Такий заклад за цією адресою вже існує."


def errors_of(establishment):
    with pytest.raises(ValidationError) as caught:
        establishment.full_clean()
    return caught.value.message_dict


# --- city must be active ---


def test_establishment_in_an_active_city_is_valid(kyiv):
    Establishment(name="Готель", type="hotel", city=kyiv, address="вул. 1").full_clean()


def test_new_establishment_in_an_inactive_city_is_rejected(donetsk):
    establishment = Establishment(
        name="Готель", type="hotel", city=donetsk, address="вул. 1"
    )

    assert errors_of(establishment) == {"city": [INACTIVE_CITY]}


def test_inactive_city_is_rejected_even_if_it_already_has_establishments(donetsk):
    # Old establishments of a city must not open the door for new ones
    # (create() does not call clean(), like a city switched off later)
    make_establishment(donetsk, name="Старий")
    establishment = Establishment(
        name="Новий", type="hotel", city=donetsk, address="вул. 1"
    )

    assert errors_of(establishment) == {"city": [INACTIVE_CITY]}


def test_moving_to_an_inactive_city_is_rejected(kyiv, donetsk):
    establishment = make_establishment(kyiv)
    establishment.city = donetsk

    assert errors_of(establishment) == {"city": [INACTIVE_CITY]}


def test_establishment_of_a_switched_off_city_stays_editable(kyiv):
    establishment = make_establishment(kyiv)
    kyiv.is_active = False
    kyiv.save()

    establishment.refresh_from_db()
    establishment.name = "Нова назва"
    establishment.full_clean()


def test_missing_city_gives_only_the_required_error():
    # clean() must not fail on self.city when there is no city
    establishment = Establishment(name="Готель", type="hotel", address="вул. 1")

    errors = errors_of(establishment)

    assert list(errors) == ["city"]
    assert len(errors["city"]) == 1
    assert INACTIVE_CITY not in errors["city"]


def test_admin_shows_the_inactive_city_error(admin_client, donetsk):
    form = {
        "name": "Готель",
        "type": "hotel",
        "city": donetsk.pk,
        "address": "вул. 1",
        "photos-TOTAL_FORMS": 0,
        "photos-INITIAL_FORMS": 0,
    }

    response = admin_client.post(reverse("admin:places_establishment_add"), form)

    assert response.status_code == 200  # the form is shown again
    assert INACTIVE_CITY in response.content.decode()
    assert not Establishment.objects.exists()


# --- no duplicates ---


def test_same_name_city_and_address_is_a_duplicate(kyiv):
    make_establishment(kyiv)
    duplicate = Establishment(
        name="Кавʼярня", type="hotel", city=kyiv, address="вул. Хрещатик, 1"
    )

    assert errors_of(duplicate) == {"__all__": [DUPLICATE]}
    with pytest.raises(IntegrityError):
        duplicate.save()


@pytest.mark.parametrize(
    ("name", "city", "address"),
    [
        ("Інша", "kyiv", "вул. Хрещатик, 1"),
        ("Кавʼярня", "lviv", "вул. Хрещатик, 1"),
        ("Кавʼярня", "kyiv", "вул. Інша, 2"),
    ],
    ids=["other-name", "other-city", "other-address"],
)
def test_one_different_part_is_not_a_duplicate(request, kyiv, name, city, address):
    make_establishment(kyiv)
    other = Establishment(
        name=name, type="hotel", city=request.getfixturevalue(city), address=address
    )

    other.full_clean()


# --- city cannot be deleted while it has establishments ---


def test_city_with_establishments_cannot_be_deleted(kyiv):
    make_establishment(kyiv)

    with pytest.raises(ProtectedError):
        kyiv.delete()
