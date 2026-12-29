from io import BytesIO

from PIL import Image

from places.models import Establishment, Review


def make_establishment(city, name="Кавʼярня", **fields):
    fields.setdefault("type", "restaurant_cafe")
    fields.setdefault("address", "вул. Хрещатик, 1")
    return Establishment.objects.create(city=city, name=name, **fields)


def make_review(establishment, author, overall_rating, **fields):
    """The other four scores are 1, so a test sees if the wrong one is used."""
    for score in ("service_quality", "customer_service", "value_for_money", "comfort"):
        fields.setdefault(score, 1)
    return Review.objects.create(
        establishment=establishment,
        author=author,
        overall_rating=overall_rating,
        **fields,
    )


def image_bytes(fmt="JPEG", size=(600, 400), color="red", **save_kwargs):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, fmt, **save_kwargs)
    return buffer.getvalue()
