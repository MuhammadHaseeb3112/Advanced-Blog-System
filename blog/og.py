"""Share images (Open Graph / Twitter) for posts without a cover image.

A 1200x630 PNG with the post title, category and author, drawn with Pillow
(its built-in font, so no system fonts are needed) and stored in media
storage under a name that changes when the title does.
"""
import hashlib
import textwrap
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1200, 630
BACKGROUND = ((49, 46, 129), (124, 58, 237))


def og_image_name(post):
    digest = hashlib.sha1(f"{post.pk}:{post.title}:{post.category_id}".encode()).hexdigest()[:10]
    return f"og/{post.slug}-{digest}.png"


def _font(size):
    return ImageFont.load_default(size=size)


def render_og_image(post):
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    start, end = BACKGROUND
    for x in range(WIDTH):
        t = x / WIDTH
        draw.line([(x, 0), (x, HEIGHT)], fill=tuple(int(start[i] + (end[i] - start[i]) * t) for i in range(3)))

    white = (255, 255, 255)
    draw.text((80, 70), "MHBlogs", font=_font(40), fill=white)
    if post.category_id:
        draw.text((80, 130), post.category.name.upper(), font=_font(28), fill=(221, 214, 254))

    y = 210
    for line in textwrap.wrap(post.title, width=30)[:4]:
        draw.text((80, y), line, font=_font(64), fill=white)
        y += 80

    author = post.author.get_full_name() or post.author.username
    draw.text((80, HEIGHT - 100), f"by {author}", font=_font(30), fill=(221, 214, 254))

    buffer = BytesIO()
    image.save(buffer, "PNG", optimize=False)
    return buffer.getvalue()


def get_or_create_og_image(post):
    """Storage name of the share image, drawing it the first time."""
    name = og_image_name(post)
    if not default_storage.exists(name):
        default_storage.save(name, ContentFile(render_og_image(post)))
    return name
