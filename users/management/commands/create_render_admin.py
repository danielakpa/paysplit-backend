import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create the initial Render administrator."

    def handle(self, *args, **options):
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL")
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD")

        if not email or not password:
            raise CommandError("Superuser environment variables are missing.")

        User = get_user_model()
        email = email.strip().lower()

        if User.objects.filter(email=email).exists():
            self.stdout.write("Administrator already exists.")
            return

        User.objects.create_superuser(
            email=email,
            password=password,
        )

        self.stdout.write(
            self.style.SUCCESS("Render administrator created successfully.")
        )