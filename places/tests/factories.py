from io import BytesIO

from PIL import Image

from places.models import Establishment


def make_establishment(city, name="Кавʼярня", **fields):
    fields.setdefault("type", "restaurant_cafe")
    fields.setdefault("address", "вул. Хрещатик, 1")
    return Establishment.objects.create(city=city, name=name, **fields)


def image_bytes(fmt="JPEG", size=(600, 400), color="red", **save_kwargs):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, fmt, **save_kwargs)
    return buffer.getvalue()
