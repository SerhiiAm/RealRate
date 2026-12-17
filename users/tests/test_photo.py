import re
import threading
import time
from io import BytesIO
from types import SimpleNamespace

import pytest
from django.contrib.admin.sites import site
from django.core.cache import cache
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.models.fields.files import FieldFile
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from config import photos
from users.models import User
from users.tests.errors import error, invalid_input

URL = reverse("profile:photo")
PHOTO_URL = re.compile(r"http://testserver/media/(users/photos/[0-9a-f]{32}\.jpg)")
INVALID_IMAGE = ("invalid_image", "Завантажте зображення у форматі JPEG, PNG або WebP")
TOO_LARGE = ("photo_too_large", "Розмір фото — не більше 5 МБ")
REQUIRED = ("required", "Оберіть фото")
ORIENTATION = 0x0112  # EXIF tag
MAKE = 0x010F  # EXIF tag: camera maker


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    """Uploaded files go to a temporary folder, not to the real media/."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        "ivan@mail.com", "Str0ng-pass!", first_name="Іван", email_verified=True
    )


def client_of(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


@pytest.fixture
def api_client(user):
    return client_of(user)


def image_bytes(fmt="JPEG", size=(600, 400), mode="RGB", color="red", **save_kwargs):
    buffer = BytesIO()
    Image.new(mode, size, color).save(buffer, fmt, **save_kwargs)
    return buffer.getvalue()


def upload(client, content=None, name="photo.jpg"):
    if content is None:
        content = image_bytes()
    file = SimpleUploadedFile(name, content)
    return client.put(URL, {"photo": file}, format="multipart")


def stored_files(media):
    folder = media / "users" / "photos"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def saved_image(user):
    user.refresh_from_db()
    with user.photo.open("rb") as file:
        image = Image.open(file)
        image.load()
    return image


def uploaded(client, user, django_capture_on_commit_callbacks):
    """Upload a photo and run the on-commit work; returns the stored name."""
    with django_capture_on_commit_callbacks(execute=True):
        assert upload(client).status_code == 200
    user.refresh_from_db()
    return user.photo.name


# --- upload ---


def test_upload_saves_photo_and_answers_with_user_block(api_client, user, media):
    response = upload(api_client)

    assert response.status_code == 200
    body = response.json()
    match = PHOTO_URL.fullmatch(body["photo"])
    assert match
    user.refresh_from_db()
    assert user.photo.name == match.group(1)
    assert stored_files(media) == [user.photo.name.split("/")[-1]]
    assert body == {
        "id": user.id,
        "email": "ivan@mail.com",
        "first_name": "Іван",
        "last_name": "",
        "role": "user",
        "photo": body["photo"],
    }
    # The profile shows the same photo
    assert api_client.get(reverse("profile:me")).json()["photo"] == body["photo"]


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_allowed_formats_are_saved_as_jpeg(api_client, user, fmt):
    response = upload(api_client, image_bytes(fmt), name=f"photo.{fmt.lower()}")

    assert response.status_code == 200
    assert saved_image(user).format == "JPEG"


def test_format_is_taken_from_content_not_from_name(api_client, user):
    # A real PNG with a wrong extension is fine
    response = upload(api_client, image_bytes("PNG"), name="photo.txt")

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("size", "stored"),
    [
        ((2000, 1000), (512, 256)),  # shrunk, proportions kept
        ((1000, 2000), (256, 512)),
        ((512, 512), (512, 512)),
        ((100, 50), (100, 50)),  # a small one is not enlarged
    ],
)
def test_photo_is_shrunk_to_fit_512(api_client, user, size, stored):
    assert upload(api_client, image_bytes(size=size)).status_code == 200

    assert saved_image(user).size == stored


def test_photo_is_turned_by_exif_orientation(api_client, user):
    exif = Image.Exif()
    exif[ORIENTATION] = 6  # the phone was held on its side

    upload(api_client, image_bytes(size=(200, 100), exif=exif))

    assert saved_image(user).size == (100, 200)


def test_exif_is_not_kept(api_client, user):
    # EXIF may hold the GPS location of the photo
    exif = Image.Exif()
    exif[MAKE] = "SpyCam"

    upload(api_client, image_bytes(exif=exif))

    assert dict(saved_image(user).getexif()) == {}


def test_transparent_background_becomes_white(api_client, user):
    content = image_bytes("PNG", size=(10, 10), mode="RGBA", color=(0, 0, 0, 0))

    upload(api_client, content, name="photo.png")

    assert all(channel > 250 for channel in saved_image(user).getpixel((5, 5)))


def test_5_mb_is_allowed_one_byte_more_is_not(api_client, user):
    # Extra bytes after the end of a JPEG are ignored by image readers
    jpeg = image_bytes()
    exactly_5_mb = jpeg + b"\0" * (photos.MAX_PHOTO_SIZE - len(jpeg))

    assert upload(api_client, exactly_5_mb).status_code == 200

    response = upload(api_client, exactly_5_mb + b"\0")

    assert response.status_code == 400
    assert response.json() == invalid_input({"photo": [TOO_LARGE]})


def test_too_many_pixels_is_rejected(api_client, user, monkeypatch):
    monkeypatch.setattr(photos, "MAX_PHOTO_PIXELS", 100 * 100)

    assert upload(api_client, image_bytes(size=(100, 100))).status_code == 200

    response = upload(api_client, image_bytes(size=(101, 100)))

    assert response.status_code == 400
    assert response.json() == invalid_input({"photo": [INVALID_IMAGE]})


def truncated_jpeg():
    noise = Image.effect_noise((600, 400), 50).convert("RGB")
    buffer = BytesIO()
    noise.save(buffer, "JPEG")
    return buffer.getvalue()[: len(buffer.getvalue()) // 2]


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (b"not an image", "photo.jpg"),
        (b"", "photo.jpg"),
        (image_bytes("GIF"), "photo.gif"),
        (image_bytes("BMP"), "photo.bmp"),
        (image_bytes("TIFF"), "photo.tiff"),
        (truncated_jpeg(), "photo.jpg"),
    ],
    ids=["text", "empty", "gif", "bmp", "tiff", "cut-off"],
)
def test_not_allowed_or_broken_file_is_rejected(api_client, user, media, content, name):
    response = upload(api_client, content, name=name)

    assert response.status_code == 400
    assert response.json() == invalid_input({"photo": [INVALID_IMAGE]})
    user.refresh_from_db()
    assert user.photo.name == ""
    assert stored_files(media) == []


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({}, {"photo": [REQUIRED]}),
        ({"photo": ""}, {"photo": [REQUIRED]}),
        ({"photo": "text instead of a file"}, {"photo": [INVALID_IMAGE]}),
    ],
    ids=["missing", "empty-field", "text"],
)
def test_missing_photo(api_client, data, errors):
    response = api_client.put(URL, data, format="multipart")

    assert response.status_code == 400
    assert response.json() == invalid_input(errors)


def test_json_is_not_accepted(api_client):
    response = api_client.put(URL, {"photo": "x"}, format="json")

    assert response.status_code == 415
    assert response.json()["code"] == "unsupported_media_type"


# --- replace ---


def test_new_photo_replaces_old_and_old_file_is_deleted(
    api_client, user, media, django_capture_on_commit_callbacks
):
    old = uploaded(api_client, user, django_capture_on_commit_callbacks)

    new = uploaded(api_client, user, django_capture_on_commit_callbacks)

    assert new != old  # new URL: browsers don't show the old one from cache
    assert stored_files(media) == [new.split("/")[-1]]


def test_failed_old_file_deletion_still_answers_with_new_photo(
    api_client, user, media, monkeypatch, caplog, django_capture_on_commit_callbacks
):
    old = uploaded(api_client, user, django_capture_on_commit_callbacks)

    def broken_delete(self, name):
        raise OSError("storage is not answering")

    monkeypatch.setattr(FileSystemStorage, "delete", broken_delete)

    with django_capture_on_commit_callbacks(execute=True):
        response = upload(api_client)

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.photo.name != old
    assert "storage is not answering" in caplog.text


def test_failed_save_keeps_old_photo_and_removes_new_file(
    api_client, user, media, monkeypatch, django_capture_on_commit_callbacks
):
    old = uploaded(api_client, user, django_capture_on_commit_callbacks)
    original_save = User.save

    def broken_save(self, *args, **kwargs):
        if kwargs.get("update_fields") == ["photo"]:
            raise RuntimeError("database error")
        return original_save(self, *args, **kwargs)

    monkeypatch.setattr(User, "save", broken_save)

    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError):
            upload(api_client)

    user.refresh_from_db()
    assert user.photo.name == old
    assert stored_files(media) == [old.split("/")[-1]]


@pytest.mark.django_db(transaction=True)
def test_two_uploads_at_once_leave_one_file(media, monkeypatch):
    # Real race: two threads, two DB connections. A pause after each file is
    # written widens the window: without the lock both would read "no old
    # photo", and the photo saved first would stay on the disk forever.
    user = User.objects.create_user("ivan@mail.com", "Str0ng-pass!")
    original = FieldFile.save

    def slow_save(self, *args, **kwargs):
        original(self, *args, **kwargs)
        time.sleep(0.3)

    monkeypatch.setattr(FieldFile, "save", slow_save)
    start = threading.Barrier(2)
    statuses = []

    def worker():
        try:
            client = client_of(user)
            start.wait()
            statuses.append(upload(client).status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert statuses == [200, 200]
    user.refresh_from_db()
    assert stored_files(media) == [user.photo.name.split("/")[-1]]


# --- delete ---


def test_delete_removes_photo_and_file(
    api_client, user, media, django_capture_on_commit_callbacks
):
    uploaded(api_client, user, django_capture_on_commit_callbacks)

    with django_capture_on_commit_callbacks(execute=True):
        response = api_client.delete(URL)

    assert response.status_code == 200
    assert response.json()["photo"] is None
    assert response.json()["email"] == "ivan@mail.com"  # the whole user block
    user.refresh_from_db()
    assert user.photo.name == ""
    assert stored_files(media) == []


def test_delete_without_photo_is_not_an_error(api_client, user):
    # e.g. a double click: the second request has nothing to delete
    response = api_client.delete(URL)

    assert response.status_code == 200
    assert response.json()["photo"] is None


def test_deleted_user_photo_file_is_deleted(
    api_client, user, media, django_capture_on_commit_callbacks
):
    uploaded(api_client, user, django_capture_on_commit_callbacks)

    with django_capture_on_commit_callbacks(execute=True):
        user.delete()

    assert stored_files(media) == []


def test_rolled_back_user_deletion_keeps_photo_file(
    api_client, user, media, django_capture_on_commit_callbacks
):
    # e.g. deleting the user fails on a related row: the user stays,
    # so the photo must stay too
    name = uploaded(api_client, user, django_capture_on_commit_callbacks)
    user_id = user.pk  # delete() sets user.pk to None

    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError), transaction.atomic():
            user.delete()
            raise RuntimeError("deletion failed")

    assert User.objects.filter(pk=user_id).exists()
    assert stored_files(media) == [name.split("/")[-1]]


# --- access ---


@pytest.mark.parametrize("method", ["put", "delete"])
def test_requires_access_token(method):
    response = getattr(APIClient(), method)(URL)

    assert response.status_code == 401
    assert response.json() == error("not_authenticated", "Потрібно увійти в акаунт")


@pytest.mark.parametrize("method", ["get", "post", "patch"])
def test_other_methods_are_not_allowed(api_client, method):
    response = getattr(api_client, method)(URL)

    assert response.status_code == 405


def test_limited_to_20_per_hour_per_user(api_client, user):
    # Uploads and deletes count together
    for _ in range(20):
        assert api_client.delete(URL).status_code == 200

    response = upload(api_client)

    assert response.status_code == 429
    assert response.json()["code"] == "throttled"
    other = User.objects.create_user("olga@mail.com", "Str0ng-pass!")
    assert upload(client_of(other)).status_code == 200


# --- admin ---


def test_admin_can_remove_but_not_upload(
    rf, admin_user, api_client, user, media, django_capture_on_commit_callbacks
):
    uploaded(api_client, user, django_capture_on_commit_callbacks)
    model_admin = site._registry[User]
    request = rf.post("/")
    request.user = admin_user

    fields = model_admin.get_form(request, user).base_fields
    assert "photo" not in fields  # no upload that skips the resizing
    assert "remove_photo" in fields

    form = SimpleNamespace(cleaned_data={"remove_photo": True})
    with django_capture_on_commit_callbacks(execute=True):
        model_admin.save_model(request, user, form, change=True)

    user.refresh_from_db()
    assert user.photo.name == ""
    assert stored_files(media) == []


def test_admin_change_page_shows_photo(
    admin_client, api_client, user, django_capture_on_commit_callbacks
):
    name = uploaded(api_client, user, django_capture_on_commit_callbacks)

    response = admin_client.get(reverse("admin:users_user_change", args=[user.pk]))

    assert response.status_code == 200
    assert f'src="/media/{name}"' in response.content.decode()
