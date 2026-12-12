"""WebP versions of post cover images.

Each cover gets WebP copies at a few widths (never wider than the original).
Their names contain a hash of the original file, so a changed cover gets new
URLs and browsers/CDNs can cache them forever ("immutable").
"""
import hashlib
import logging
import posixpath
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

WIDTHS = (480, 960, 1440)
QUALITY = 80


def _source_hash(name, size):
    return hashlib.sha1(f"{name}:{size}".encode()).hexdigest()[:10]


def build_renditions(post, save=True):
    """Create the WebP files for post.featured_image and record them on the
    post as {"source": name, "sizes": [[width, height, name], ...]}.
    Also fills featured_image_width/height. Returns the sizes list."""
    field = post.featured_image
    if not field:
        if post.image_renditions:
            post.image_renditions = {}
            if save:
                type(post).objects.filter(pk=post.pk).update(image_renditions={})
        return []

    try:
        field.open("rb")
        data = field.read()
        field.close()
        image = ImageOps.exif_transpose(Image.open(BytesIO(data)))
        image.load()
    except Exception:  # noqa: BLE001 - a broken upload must not break saving
        logger.warning("Could not read cover image for post %s", post.pk, exc_info=True)
        return []

    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")

    stem = posixpath.splitext(posixpath.basename(field.name))[0][:60]
    digest = _source_hash(field.name, len(data))
    widths = sorted({w for w in WIDTHS if w < image.width} | {min(image.width, WIDTHS[-1])})

    renditions = []
    for width in widths:
        height = round(image.height * width / image.width)
        name = f"blog_images/webp/{stem}-{digest}-{width}.webp"
        if not default_storage.exists(name):
            resized = image if width == image.width else image.resize((width, height), Image.LANCZOS)
            buffer = BytesIO()
            resized.save(buffer, "WEBP", quality=QUALITY, method=4)
            default_storage.save(name, ContentFile(buffer.getvalue()))
        renditions.append([width, height, name])

    post.image_renditions = {"source": field.name, "sizes": renditions}
    post.featured_image_width, post.featured_image_height = image.width, image.height
    if save:
        type(post).objects.filter(pk=post.pk).update(
            image_renditions=post.image_renditions,
            featured_image_width=image.width,
            featured_image_height=image.height,
        )
        # update() sends no signals: cached pages must pick up the new URLs.
        from blog.cache import bump_content_version

        bump_content_version()
    return renditions


def needs_renditions(post):
    current = post.featured_image.name if post.featured_image else ""
    return (post.image_renditions or {}).get("source", "") != current
