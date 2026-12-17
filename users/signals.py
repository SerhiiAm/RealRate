from django.db.models.signals import post_delete
from django.dispatch import receiver

from config.photos import delete_photo_file_on_commit

from .models import User


@receiver(post_delete, sender=User)
def delete_photo_file(sender, instance, **kwargs):
    """Django deletes the row but not the file: without this the photo of a
    deleted user stays on the disk forever."""
    delete_photo_file_on_commit(instance.photo.name)
