import pytest

from places.models import City


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    """Uploaded files go to a temporary folder, not to the real media/."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture
def kyiv(db):
    # The cities come from the data migration 0002_add_cities
    return City.objects.get(name="Київ")


@pytest.fixture
def lviv(db):
    return City.objects.get(name="Львів")


@pytest.fixture
def donetsk(db):
    """Switched off, as on the server."""
    city = City.objects.get(name="Донецьк")
    city.is_active = False
    city.save()
    return city
