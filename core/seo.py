"""robots.txt and sitemap.xml."""
from django.contrib.sitemaps import Sitemap
from django.contrib.sites.requests import RequestSite
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import reverse
from django.views.decorators.cache import cache_page
from django.views.decorators.http import require_GET

from blog.models import BlogPost


class StaticPagesSitemap(Sitemap):
    changefreq = "daily"
    priority = 0.8

    def items(self):
        return ["home", "blog_list"]

    def location(self, item):
        return reverse(item)


class PostSitemap(Sitemap):
    """Every published post (scheduled posts appear once their time comes)."""

    changefreq = "weekly"
    priority = 0.6
    limit = 50000

    def items(self):
        return (
            BlogPost.objects.published()
            .only("slug", "updated_at")
            .order_by("-updated_at", "pk")
        )

    def location(self, post):
        return reverse("blog_detail", kwargs={"slug": post.slug})

    def lastmod(self, post):
        return post.updated_at


SITEMAPS = {"pages": StaticPagesSitemap, "posts": PostSitemap}


@require_GET
@cache_page(60 * 15)
def sitemap_xml(request):
    # The domain comes from the request (correct behind the proxy, in
    # development and on any host in ALLOWED_HOSTS), not the Sites table.
    site = RequestSite(request)
    urls = []
    for sitemap_class in SITEMAPS.values():
        urls.extend(sitemap_class().get_urls(site=site, protocol=request.scheme))
    return TemplateResponse(
        request, "sitemap.xml", {"urlset": urls}, content_type="application/xml; charset=utf-8"
    )


ROBOTS_DISALLOW = [
    "/admin/",
    "/accounts/",
    "/api/",
    "/dashboard/",
    "/profile/",
    "/create-post/",
    "/update-post/",
    "/delete-post/",
    "/my-posts/",
    "/saved-posts/",
    "/liked-posts/",
    "/commented-posts/",
    "/notifications/",
    "/users/",
    "/manage-comments/",
    "/manage-categories/",
    "/manage-tags/",
    "/health/",
]


@require_GET
def robots_txt(request):
    lines = ["User-agent: *", "Allow: /"]
    lines += [f"Disallow: {path}" for path in ROBOTS_DISALLOW]
    lines += ["", f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}", ""]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")
