import importlib
import os
from unittest import mock

import config.settings

DISK = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
STATIC = {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}


def storages_from_settings(**env):
    """Run settings.py again with these extra variables and read STORAGES."""
    real = {
        key: value for key, value in os.environ.items() if not key.startswith("AWS_")
    }
    with mock.patch.dict(os.environ, {**real, **env}, clear=True):
        storages = importlib.reload(config.settings).STORAGES
    importlib.reload(config.settings)  # back to the real environment
    return storages


def test_without_bucket_files_stay_on_disk():
    assert storages_from_settings() == {"default": DISK, "staticfiles": STATIC}


def test_empty_bucket_keeps_files_on_disk():
    assert storages_from_settings(AWS_STORAGE_BUCKET_NAME=" ")["default"] == DISK


def test_bucket_sends_files_to_s3_with_plain_links():
    storages = storages_from_settings(
        AWS_STORAGE_BUCKET_NAME="realrate-avatars", AWS_S3_REGION_NAME="eu-north-1"
    )

    assert storages == {
        "default": {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "bucket_name": "realrate-avatars",
                "region_name": "eu-north-1",
                "default_acl": None,
                "querystring_auth": False,
                "addressing_style": "virtual",
            },
        },
        "staticfiles": STATIC,
    }


def test_bucket_without_region_leaves_region_to_boto3():
    storages = storages_from_settings(AWS_STORAGE_BUCKET_NAME="realrate-avatars")

    assert storages["default"]["OPTIONS"]["region_name"] is None
