"""Photos are added only in the admin, inside the establishment page."""

import re

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.urls import reverse
from PIL import Image

from config import photos
from places.models import Establishment, EstablishmentPhoto
from places.tests.factories import image_bytes, make_establishment

pytestmark = pytest.mark.django_db

ADD_URL = reverse("admin:places_establishment_add")
PHOTO_NAME = re.compile(r"establishments/photos/[0-9a-f]{32}\.jpg")
TOO_MANY = "Можна додати не більше 3 фото."
INVALID_IMAGE = "Завантажте зображення у форматі JPEG, PNG або WebP"
TOO_LARGE = "Розмір фото — не більше 5 МБ"
MAKE = 0x010F  # EXIF tag: camera maker


def stored_files(media):
    folder = media / "establishments" / "photos"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def file_name(photo):
    return photo.image.name.split("/")[-1]


def new_establishment_form(city, *files):
    form = {
        "name": "Готель",
        "type": "hotel",
        "city": city.pk,
        "address": "вул. 1",
        "photos-TOTAL_FORMS": len(files),
        "photos-INITIAL_FORMS": 0,
    }
    for number, content in enumerate(files):
        form[f"photos-{number}-image"] = SimpleUploadedFile("photo.jpg", content)
    return form


def change_form(establishment, delete=(), replace=None, *new_files):
    """The change page as the admin sends it: saved photos + new ones."""
    saved = list(establishment.photos.all())
    form = {
        "name": establishment.name,
        "type": establishment.type,
        "city": establishment.city_id,
        "address": establishment.address,
        "photos-TOTAL_FORMS": len(saved) + len(new_files),
        "photos-INITIAL_FORMS": len(saved),
    }
    for number, photo in enumerate(saved):
        form[f"photos-{number}-id"] = photo.pk
        form[f"photos-{number}-establishment"] = establishment.pk
        if photo in delete:
            form[f"photos-{number}-DELETE"] = "on"
        if photo == replace:
            form[f"photos-{number}-image"] = SimpleUploadedFile(
                "new.jpg", image_bytes()
            )
    for number, content in enumerate(new_files, start=len(saved)):
        form[f"photos-{number}-image"] = SimpleUploadedFile("photo.jpg", content)
    return form


def change_url(establishment):
    return reverse("admin:places_establishment_change", args=[establishment.pk])


def saved_photo(establishment, content=None):
    """A photo saved straight to the DB, as if added earlier."""
    return EstablishmentPhoto.objects.create(
        establishment=establishment,
        image=ContentFile(content or image_bytes(), name="photo.jpg"),
    )


def stored_image(photo):
    with photo.image.open("rb") as file:
        image = Image.open(file)
        image.load()
    return image


# --- adding ---


def test_admin_adds_establishment_with_photo(admin_client, kyiv, media):
    response = admin_client.post(ADD_URL, new_establishment_form(kyiv, image_bytes()))

    assert response.status_code == 302
    photo = Establishment.objects.get().photos.get()
    assert PHOTO_NAME.fullmatch(photo.image.name)
    assert stored_files(media) == [file_name(photo)]
    assert stored_image(photo).format == "JPEG"


@pytest.mark.parametrize(
    ("size", "stored"),
    [
        ((3000, 2000), (1280, 853)),  # shrunk, proportions kept
        ((2000, 3000), (853, 1280)),
        ((1280, 1280), (1280, 1280)),
        ((800, 600), (800, 600)),  # a small one is not enlarged
    ],
)
def test_photo_is_shrunk_to_fit_1280(admin_client, kyiv, size, stored):
    admin_client.post(ADD_URL, new_establishment_form(kyiv, image_bytes(size=size)))

    photo = EstablishmentPhoto.objects.get()
    assert stored_image(photo).size == stored


def test_png_is_saved_as_jpeg(admin_client, kyiv):
    admin_client.post(ADD_URL, new_establishment_form(kyiv, image_bytes("PNG")))

    assert stored_image(EstablishmentPhoto.objects.get()).format == "JPEG"


def test_exif_is_not_kept(admin_client, kyiv):
    exif = Image.Exif()
    exif[MAKE] = "SpyCam"

    admin_client.post(ADD_URL, new_establishment_form(kyiv, image_bytes(exif=exif)))

    assert dict(stored_image(EstablishmentPhoto.objects.get()).getexif()) == {}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        # A GIF is a real image, so Django lets it through: our check stops it
        (image_bytes("GIF"), INVALID_IMAGE),
        (image_bytes() + b"\0" * photos.MAX_PHOTO_SIZE, TOO_LARGE),
    ],
    ids=["gif", "over-5-mb"],
)
def test_bad_photo_shows_error_and_saves_nothing(
    admin_client, kyiv, media, content, message
):
    response = admin_client.post(ADD_URL, new_establishment_form(kyiv, content))

    assert response.status_code == 200  # the form is shown again
    assert message in response.content.decode()
    assert not Establishment.objects.exists()
    assert stored_files(media) == []


# --- at most 3 photos ---


def test_three_photos_are_allowed(admin_client, kyiv):
    form = new_establishment_form(kyiv, *[image_bytes()] * 3)

    assert admin_client.post(ADD_URL, form).status_code == 302
    assert EstablishmentPhoto.objects.count() == 3


def test_four_photos_are_rejected(admin_client, kyiv, media):
    # The admin page hides the "add" link after 3, but a request can send more
    response = admin_client.post(
        ADD_URL, new_establishment_form(kyiv, *[image_bytes()] * 4)
    )

    assert response.status_code == 200
    assert TOO_MANY in response.content.decode()
    assert not Establishment.objects.exists()
    assert stored_files(media) == []


def test_saved_photos_count_toward_the_limit(admin_client, kyiv):
    establishment = make_establishment(kyiv)
    for _ in range(3):
        saved_photo(establishment)

    response = admin_client.post(
        change_url(establishment), change_form(establishment, (), None, image_bytes())
    )

    assert response.status_code == 200
    assert TOO_MANY in response.content.decode()
    assert establishment.photos.count() == 3


def test_establishment_with_3_photos_can_still_be_saved(admin_client, kyiv):
    establishment = make_establishment(kyiv)
    for _ in range(3):
        saved_photo(establishment)
    form = change_form(establishment)
    form["name"] = "Нова назва"

    assert admin_client.post(change_url(establishment), form).status_code == 302
    establishment.refresh_from_db()
    assert establishment.name == "Нова назва"


# --- saved photos ---


def test_saving_again_does_not_touch_saved_photos(admin_client, kyiv, media):
    establishment = make_establishment(kyiv)
    # Bigger than 1280: if it were processed again, it would be shrunk
    photo = saved_photo(establishment, image_bytes(size=(2000, 1000)))
    name, content = photo.image.name, photo.image.read()

    response = admin_client.post(change_url(establishment), change_form(establishment))

    assert response.status_code == 302
    photo.refresh_from_db()
    assert photo.image.name == name
    assert photo.image.read() == content
    assert stored_files(media) == [file_name(photo)]


def test_saved_photo_cannot_be_replaced(admin_client, kyiv, media):
    # A new file in the same row would leave the old file on the disk forever:
    # to change a photo, delete it and add a new one
    establishment = make_establishment(kyiv)
    photo = saved_photo(establishment)
    name = photo.image.name

    admin_client.post(change_url(establishment), change_form(establishment, (), photo))

    photo.refresh_from_db()
    assert photo.image.name == name
    assert stored_files(media) == [file_name(photo)]


def test_admin_deletes_photo_and_its_file(
    admin_client, kyiv, media, django_capture_on_commit_callbacks
):
    establishment = make_establishment(kyiv)
    deleted = saved_photo(establishment)
    kept = saved_photo(establishment)

    with django_capture_on_commit_callbacks(execute=True):
        response = admin_client.post(
            change_url(establishment), change_form(establishment, (deleted,))
        )

    assert response.status_code == 302
    assert list(establishment.photos.all()) == [kept]
    assert stored_files(media) == [file_name(kept)]


def test_deleted_establishment_takes_its_photo_files(
    kyiv, media, django_capture_on_commit_callbacks
):
    establishment = make_establishment(kyiv)
    saved_photo(establishment)
    saved_photo(establishment)
    other = saved_photo(make_establishment(kyiv, name="Інший"))

    with django_capture_on_commit_callbacks(execute=True):
        establishment.delete()

    assert stored_files(media) == [file_name(other)]


def test_rolled_back_deletion_keeps_the_file(
    kyiv, media, django_capture_on_commit_callbacks
):
    photo = saved_photo(make_establishment(kyiv))
    photo_id, name = photo.pk, file_name(photo)  # delete() sets photo.pk to None

    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError), transaction.atomic():
            photo.delete()
            raise RuntimeError("deletion failed")

    assert EstablishmentPhoto.objects.filter(pk=photo_id).exists()
    assert stored_files(media) == [name]
