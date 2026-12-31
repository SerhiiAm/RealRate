from decimal import ROUND_HALF_UP

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import City, Establishment, EstablishmentPhoto, EstablishmentType, Review


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = City
        fields = (
            "id",
            "name",
            "is_active",
        )


class EstablishmentPhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = EstablishmentPhoto
        fields = (
            "id",
            "image",
        )


class EstablishmentSerializer(serializers.ModelSerializer):
    city = CitySerializer(read_only=True)
    photos = EstablishmentPhotoSerializer(many=True, read_only=True)
    rating = serializers.DecimalField(
        max_digits=2,
        decimal_places=1,
        rounding=ROUND_HALF_UP,
        coerce_to_string=False,
        read_only=True,
    )
    reviews_count = serializers.IntegerField(read_only=True)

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
            "rating",
            "reviews_count",
            "photos",
        )


class ReviewAuthorSerializer(serializers.ModelSerializer):
    """Author of a review: the email is never shown"""

    class Meta:
        model = get_user_model()
        fields = (
            "id",
            "first_name",
            "last_name",
            "photo",
        )


class ReviewEstablishmentSerializer(serializers.ModelSerializer):
    city = CitySerializer(read_only=True)

    class Meta:
        model = Establishment
        fields = (
            "id",
            "name",
            "city",
            "address",
        )


class ReviewSerializer(serializers.ModelSerializer):
    author = ReviewAuthorSerializer(read_only=True)

    class Meta:
        model = Review
        fields = (
            "id",
            "author",
            "service_quality",
            "customer_service",
            "value_for_money",
            "comfort",
            "overall_rating",
            "description",
            "created_at",
            "updated_at",
        )


class MyReviewSerializer(serializers.ModelSerializer):
    establishment = ReviewEstablishmentSerializer(read_only=True)

    class Meta:
        model = Review
        fields = (
            "id",
            "establishment",
            "service_quality",
            "customer_service",
            "value_for_money",
            "comfort",
            "overall_rating",
            "description",
            "created_at",
            "updated_at",
        )


class EstablishmentFilterSerializer(serializers.Serializer):
    """Checks the filters from the URL: ?city=<id>&type=<code>"""

    city = serializers.IntegerField(required=False)
    type = serializers.ChoiceField(choices=EstablishmentType.choices, required=False)
