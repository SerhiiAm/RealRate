import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from places.models import City

pytestmark = pytest.mark.django_db

URL = "/api/places/cities/"


def test_cities_are_public():
    response = APIClient().get(URL)

    assert response.status_code == 200
    # The cities come from the data migration 0002_add_cities
    assert len(response.data) == 25
    assert set(response.data[0]) == {"id", "name", "is_active"}


def test_cities_are_sorted_by_name():
    # Added last, but must come first: the migration cities are already sorted
    City.objects.create(name="Біла Церква")

    response = APIClient().get(URL)

    assert response.data[0]["name"] == "Біла Церква"


def test_broken_token_does_not_block_cities():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer broken")

    response = client.get(URL)

    assert response.status_code == 200


def test_inactive_city_stays_in_the_list():
    City.objects.filter(name="Донецьк").update(is_active=False)

    response = APIClient().get(URL)

    active = {city["name"]: city["is_active"] for city in response.data}
    assert active["Донецьк"] is False
    assert active["Київ"] is True


def test_city_cannot_be_created_through_the_api():
    response = APIClient().post(URL, {"name": "Нове місто"})

    assert response.status_code == 405
    assert not City.objects.filter(name="Нове місто").exists()


def test_admin_cannot_add_or_delete_cities(admin_client):
    city = City.objects.get(name="Київ")
    add_url = reverse("admin:places_city_add")
    delete_url = reverse("admin:places_city_delete", args=[city.pk])

    assert admin_client.get(add_url).status_code == 403
    assert admin_client.post(delete_url, {"post": "yes"}).status_code == 403
    assert City.objects.filter(pk=city.pk).exists()


def test_admin_changes_only_the_active_status(admin_client):
    city = City.objects.get(name="Київ")
    url = reverse("admin:places_city_change", args=[city.pk])

    # An unchecked checkbox is not sent, so is_active becomes False
    response = admin_client.post(url, {"name": "Інша назва"})

    city.refresh_from_db()
    assert response.status_code == 302
    assert city.is_active is False
    assert city.name == "Київ"


def test_admin_switches_a_city_off_in_the_list(admin_client):
    cities = list(City.objects.all())
    form = {
        "form-TOTAL_FORMS": len(cities),
        "form-INITIAL_FORMS": len(cities),
        "_save": "Save",
    }
    for number, city in enumerate(cities):
        form[f"form-{number}-id"] = city.pk
        if city.name != "Донецьк":
            form[f"form-{number}-is_active"] = "on"

    response = admin_client.post(reverse("admin:places_city_changelist"), form)

    assert response.status_code == 302
    inactive = City.objects.filter(is_active=False)
    assert [city.name for city in inactive] == ["Донецьк"]
