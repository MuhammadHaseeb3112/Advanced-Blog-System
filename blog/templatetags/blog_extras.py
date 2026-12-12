"""Template helpers for post bodies.

render_content turns a small, safe subset of Markdown into HTML: "## " and
"### " headings, "- " lists, "> " quotes, ``` code blocks and `inline code`.
Everything is escaped first, so authors cannot inject HTML.
"""
import math
import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

INLINE_CODE = re.compile(r"`([^`]+)`")
BOLD = re.compile(r"\*\*([^*]+)\*\*")


def _inline(text):
    text = escape(text)
    text = INLINE_CODE.sub(r"<code>\1</code>", text)
    return BOLD.sub(r"<strong>\1</strong>", text)


@register.filter
def render_content(value):
    lines = (value or "").replace("\r\n", "\n").split("\n")
    html, paragraph, items = [], [], []
    in_code, code = False, []

    def flush():
        if paragraph:
            html.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()
        if items:
            html.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if in_code:
                html.append(f"<pre><code>{escape(chr(10).join(code))}</code></pre>")
                code, in_code = [], False
            else:
                flush()
                in_code = True
            continue
        if in_code:
            code.append(line)
            continue
        if not stripped:
            flush()
        elif stripped.startswith("### "):
            flush()
            html.append(f"<h3>{_inline(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            flush()
            html.append(f"<h2>{_inline(stripped[3:])}</h2>")
        elif stripped.startswith("- "):
            if paragraph:
                flush()
            items.append(stripped[2:])
        elif stripped.startswith("> "):
            flush()
            html.append(f"<blockquote>{_inline(stripped[2:])}</blockquote>")
        else:
            if items:
                flush()
            paragraph.append(stripped)
    if in_code:
        html.append(f"<pre><code>{escape(chr(10).join(code))}</code></pre>")
    flush()
    return mark_safe("\n".join(html))


_CODE_BLOCK = re.compile(r"```.*?(```|$)", re.S)
_WORD = re.compile(r"[A-Za-z0-9\u00C0-\uFFFF]+(?:['’][A-Za-z]+)?")
WORDS_PER_MINUTE = 230
CODE_LINES_PER_MINUTE = 50


def reading_minutes(value):
    """Minutes to read a post body.

    Prose words are counted without Markdown symbols (#, -, >, `), at
    about 230 words per minute; code blocks are read per line (about 50
    lines per minute) instead of per "word". Never less than 1 minute.
    """
    text = value or ""
    code_lines = sum(
        len([line for line in block.group(0).splitlines()[1:] if line.strip() and line.strip() != "```"])
        for block in _CODE_BLOCK.finditer(text)
    )
    prose = _CODE_BLOCK.sub(" ", text)
    words = len(_WORD.findall(prose))
    return max(1, math.ceil(words / WORDS_PER_MINUTE + code_lines / CODE_LINES_PER_MINUTE))


@register.filter
def read_time(value):
    """Minutes to read (see reading_minutes)."""
    return reading_minutes(value)


@register.filter
def display_name(user):
    return (user.get_full_name() or user.username) if user else ""


ICONS = {
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "dashboard": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "pen": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "trash": '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="m19 6-1 14H6L5 6"/>',
}


@register.simple_tag
def icon(name, size=18):
    """Inline SVG icon (replaces the Font Awesome stylesheet, which blocked rendering)."""
    return mark_safe(
        f'<svg class="icon" width="{int(size)}" height="{int(size)}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true">{ICONS[name]}</svg>'
    )


# =========================================
# SEO: canonical URL and Article JSON-LD
# =========================================

_JSON_SCRIPT_ESCAPES = {ord(">"): "\\u003E", ord("<"): "\\u003C", ord("&"): "\\u0026"}


@register.simple_tag(takes_context=True)
def post_canonical_url(context, post):
    """Absolute URL of a post without query string, for rel=canonical."""
    from django.urls import reverse

    path = reverse("blog_detail", kwargs={"slug": post.slug})
    request = context.get("request")
    return request.build_absolute_uri(path) if request else path


@register.simple_tag(takes_context=True)
def article_json_ld(context, post):
    """<script type="application/ld+json"> with schema.org Article data."""
    import json

    from django.templatetags.static import static
    from django.utils.html import strip_tags
    from django.utils.text import Truncator

    request = context.get("request")

    def absolute(path):
        return request.build_absolute_uri(path) if request else path

    url = post_canonical_url(context, post)
    description = post.short_description or Truncator(strip_tags(post.content)).chars(200)
    image = post_og_image_url(context, post)
    published = post.publish_at or post.created_at

    data = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": post.title[:110],
        "description": description,
        "image": [absolute(image)],
        "datePublished": published.isoformat(),
        "dateModified": (post.updated_at or published).isoformat(),
        "author": {"@type": "Person", "name": display_name(post.author)},
        "publisher": {
            "@type": "Organization",
            "name": "MHBlogs",
            "logo": {"@type": "ImageObject", "url": absolute(static("brand/apple-touch-icon.png"))},
        },
        "mainEntityOfPage": {"@type": "WebPage", "@id": url},
        "url": url,
        "wordCount": len(_WORD.findall(_CODE_BLOCK.sub(" ", post.content or ""))),
        "timeRequired": f"PT{reading_minutes(post.content)}M",
    }
    if post.category_id:
        data["articleSection"] = post.category.name
    keywords = [tag.name for tag in post.tags.all()]
    if keywords:
        data["keywords"] = ", ".join(keywords)

    payload = json.dumps(data, ensure_ascii=False).translate(_JSON_SCRIPT_ESCAPES)
    return mark_safe(f'<script type="application/ld+json">{payload}</script>')


# =========================================
# COVER IMAGES: WebP, width/height, lazy loading
# =========================================

_IMAGE_SIZES = {
    # variant: (sizes attribute, eager?)
    "hero": ("(max-width: 1240px) 100vw, 1200px", True),
    "card": ("(max-width: 700px) 100vw, (max-width: 1100px) 50vw, 420px", False),
    "thumb": ("(max-width: 700px) 100vw, 320px", False),
}
_DEFAULT_COVER = ("brand/og-default.jpg", 1200, 630)


@register.simple_tag
def post_image(post, variant="card", alt=None):
    """<picture> with WebP sources (blog/images.py), the original as
    fallback, width/height to avoid layout shift, and lazy loading below the
    fold. Posts without a cover get the default brand image."""
    from django.core.files.storage import default_storage
    from django.templatetags.static import static
    from django.utils.html import format_html

    sizes_attr, eager = _IMAGE_SIZES.get(variant, _IMAGE_SIZES["card"])
    loading = 'fetchpriority="high"' if eager else 'loading="lazy"'
    alt_text = post.title if alt is None else alt

    if not post.featured_image:
        path, width, height = _DEFAULT_COVER
        return format_html(
            '<img class="cover" src="{}" alt="" width="{}" height="{}" decoding="async" {}>',
            static(path), width, height, mark_safe(loading),
        )

    renditions = (getattr(post, "image_renditions", None) or {}).get("sizes") or []
    width = getattr(post, "featured_image_width", None)
    height = getattr(post, "featured_image_height", None)
    size_attrs = format_html(' width="{}" height="{}"', width, height) if width and height else ""
    img = format_html(
        '<img class="cover" src="{}" alt="{}"{} decoding="async" {}>',
        post.featured_image.url, alt_text, size_attrs, mark_safe(loading),
    )
    if not renditions:
        return img
    srcset = ", ".join(f"{default_storage.url(name)} {w}w" for w, _h, name in renditions)
    return format_html(
        '<picture class="cover"><source type="image/webp" srcset="{}" sizes="{}">{}</picture>',
        srcset, sizes_attr, img,
    )


@register.simple_tag(takes_context=True)
def post_og_image_url(context, post):
    """Absolute URL of the post's share image: its cover, or a generated
    1200x630 card with the title (blog/og.py) when it has none."""
    from django.urls import reverse

    request = context.get("request")
    path = post.featured_image.url if post.featured_image else reverse("post_og_image", kwargs={"slug": post.slug})
    return request.build_absolute_uri(path) if request else path
