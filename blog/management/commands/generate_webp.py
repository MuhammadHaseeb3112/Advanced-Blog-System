"""Create WebP copies (and width/height) for every post cover that lacks them.

    python manage.py generate_webp          # only missing or outdated ones
    python manage.py generate_webp --all    # rebuild every post

Runs on container start (docker/entrypoint.sh); quick when nothing is missing.
"""
from django.core.management.base import BaseCommand

from blog.images import build_renditions, needs_renditions
from blog.models import BlogPost


class Command(BaseCommand):
    help = "Create WebP versions of post cover images."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Rebuild every post.")

    def handle(self, *args, **options):
        done = 0
        posts = BlogPost.objects.exclude(featured_image="").exclude(featured_image=None)
        for post in posts.only("pk", "featured_image", "image_renditions").iterator():
            if options["all"] or needs_renditions(post):
                if build_renditions(post):
                    done += 1
        self.stdout.write(f"WebP covers created for {done} post(s).")
