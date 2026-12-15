from django.db.models.signals import post_delete
from django.dispatch import receiver

from config.photos import delete_photo_file_on_commit

from .models import EstablishmentPhoto


@receiver(post_delete, sender=EstablishmentPhoto)
def delete_establishment_photo_file(sender, instance, **kwargs):
    """Django deletes the row but not the file."""
    delete_photo_file_on_commit(instance.image.name)
