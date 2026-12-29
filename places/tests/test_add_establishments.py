"""The data migration 0006 that adds the first establishments."""

from importlib import import_module

import pytest
from django.apps import apps

from places.models import City, Establishment

migration = import_module("places.migrations.0006_add_establishments")

pytestmark = pytest.mark.django_db


def run_migration():
    migration.add_establishments(apps, schema_editor=None)


def test_adds_valid_establishments_with_all_their_fields():
    run_migration()

    fields = ("name", "type", "city__name", "address", "description", "phone")
    saved = Establishment.objects.order_by("pk").values_list(*fields, "website")
    assert list(saved) == [tuple(row.values()) for row in migration.ESTABLISHMENTS]
    assert len(saved) == 10
    for establishment in Establishment.objects.all():
        establishment.full_clean()  # migrations skip the validators


def test_establishment_that_already_exists_stays_as_it_is():
    row = migration.ESTABLISHMENTS[0]
    existing = Establishment.objects.create(
        name=row["name"],
        city=City.objects.get(name=row["city"]),
        address=row["address"],
        type="hotel",
        description="Додано вручну",
    )

    run_migration()

    assert Establishment.objects.count() == 10
    existing.refresh_from_db()
    assert existing.type == "hotel"
    assert existing.description == "Додано вручну"


def test_another_address_of_the_same_name_is_a_different_establishment():
    row = migration.ESTABLISHMENTS[0]
    Establishment.objects.create(
        name=row["name"],
        city=City.objects.get(name=row["city"]),
        address="вул. Інша, 1",
        type=row["type"],
    )

    run_migration()

    assert Establishment.objects.count() == 11
