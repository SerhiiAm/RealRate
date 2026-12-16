from rest_framework import serializers

from .models import City, Establishment, EstablishmentPhoto, EstablishmentType


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = City
        fields = ("id", "name", "is_active")


class EstablishmentPhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = EstablishmentPhoto
        fields = ("id", "image")


class EstablishmentSerializer(serializers.ModelSerializer):
    city = CitySerializer(read_only=True)
    photos = EstablishmentPhotoSerializer(many=True, read_only=True)

    class Meta:
        model = Establishment
        fields = (
            "id",
            "name",
            "type",
            "city",
            "address",
            "description",
            "phone",
            "website",
            "photos",
        )


class EstablishmentFilterSerializer(serializers.Serializer):
    """Checks the filters from the URL: ?city=<id>&type=<code>"""

    city = serializers.IntegerField(required=False)
    type = serializers.ChoiceField(choices=EstablishmentType.choices, required=False)
