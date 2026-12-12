import importlib
import json
import re
from unittest import mock

from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.views import APIView

from blog.tests.factories import make_post, make_tag, make_user


class LoginRateLimitTests(TestCase):
    def setUp(self):
        self.user = make_user(email="victim@example.com", password="right-pass-123")

    def login(self, password, ip="10.0.0.1"):
        return self.client.post(
            "/accounts/login/",
            {"username": "victim@example.com", "password": password},
            REMOTE_ADDR=ip,
        )

    def test_ten_wrong_logins_are_locked_out(self):
        codes = [self.login("wrong").status_code for _ in range(10)]
        self.assertEqual(codes[:4], [200] * 4)  # form shown again with an error
        self.assertEqual(codes[-1], 429)
        self.assertIn(429, codes[:6])
        # Even the right password is refused while locked.
        self.assertEqual(self.login("right-pass-123").status_code, 429)

    def test_lockout_is_per_ip_so_others_can_still_log_in(self):
        for _ in range(6):
            self.login("wrong", ip="10.0.0.1")
        self.assertEqual(self.login("right-pass-123", ip="10.0.0.2").status_code, 302)

    def test_jwt_token_endpoint_is_limited_too(self):
        codes = [
            self.client.post(
                "/api/token/", {"email": "victim@example.com", "password": "wrong"},
                REMOTE_ADDR="10.0.0.3",
            ).status_code
            for _ in range(10)
        ]
        self.assertEqual(codes[0], 401)
        self.assertEqual(codes[-1], 429)


class RobotsAndSitemapTests(TestCase):
    def test_robots_txt(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        body = response.content.decode()
        self.assertIn("User-agent: *", body)
        self.assertIn("Disallow: /admin/", body)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", body)

    def test_sitemap_lists_every_published_post_only(self):
        published = [make_post() for _ in range(3)]
        draft = make_post(status="draft")
        scheduled = make_post(publish_at=timezone.now() + timezone.timedelta(days=2))
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/xml"))
        body = response.content.decode()
        for post in published:
            self.assertIn(f"<loc>http://testserver/blogs/{post.slug}/</loc>", body)
        self.assertNotIn(draft.slug, body)
        self.assertNotIn(scheduled.slug, body)
        self.assertIn("<loc>http://testserver/</loc>", body)
        self.assertIn("<lastmod>", body)


class PostSeoTests(TestCase):
    def test_canonical_and_article_json_ld(self):
        post = make_post(title="Tricky </script><b> title & more", short_description="Short desc")
        post.tags.add(make_tag("Django"))
        response = self.client.get(f"/blogs/{post.slug}/?utm_source=x")
        html = response.content.decode()
        self.assertIn(f'<link rel="canonical" href="http://testserver/blogs/{post.slug}/">', html)

        match = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(match)
        self.assertNotIn("</script><b>", match.group(1))  # cannot break out of the tag
        data = json.loads(match.group(1))
        self.assertEqual(data["@type"], "Article")
        self.assertEqual(data["headline"], post.title)
        self.assertEqual(data["description"], "Short desc")
        self.assertEqual(data["mainEntityOfPage"]["@id"], f"http://testserver/blogs/{post.slug}/")
        self.assertEqual(data["keywords"], "Django")
        self.assertIn("datePublished", data)
        self.assertIn("dateModified", data)


class SecurityHeaderTests(TestCase):
    def test_csp_with_nonce_on_inline_scripts(self):
        post = make_post()
        response = self.client.get(f"/blogs/{post.slug}/")
        csp = response["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("'unsafe-inline'", csp.split("script-src")[1].split(";")[0])
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        html = response.content.decode()
        # Every inline <script> carries this response's nonce.
        for tag in re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*application/ld\+json)[^>]*>", html):
            self.assertIn(f'nonce="{nonce}"', tag)
        self.assertNotRegex(html, r"\son(load|click|error|submit)=")

    def test_permissions_policy(self):
        policy = self.client.get("/robots.txt")["Permissions-Policy"]
        self.assertIn("camera=()", policy)
        self.assertIn("geolocation=()", policy)
        self.assertIn("fullscreen=(self)", policy)

    def test_production_hsts_includes_subdomains(self):
        prod = importlib.import_module("core.settings.production")
        self.assertGreaterEqual(prod.SECURE_HSTS_SECONDS, 31536000)
        self.assertTrue(prod.SECURE_HSTS_INCLUDE_SUBDOMAINS)
        self.assertNotIn("security.W005", prod.SILENCED_SYSTEM_CHECKS)

    def test_hsts_header_on_https(self):
        with self.settings(SECURE_HSTS_SECONDS=31536000, SECURE_HSTS_INCLUDE_SUBDOMAINS=True):
            response = self.client.get("/robots.txt", secure=True)
        self.assertEqual(response["Strict-Transport-Security"], "max-age=31536000; includeSubDomains")


class HealthTests(TestCase):
    def test_healthy(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "checks": {"database": "ok", "cache": "ok"}})
        self.assertIn("no-cache", response["Cache-Control"])

    def test_unhealthy_when_cache_is_down(self):
        with mock.patch("core.health.cache.set", side_effect=ConnectionError("redis down")), \
                self.assertLogs("core.health", "ERROR"):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["checks"]["cache"], "error")


def _api_patterns(resolver=None, prefix=""):
    resolver = resolver or get_resolver()
    for item in resolver.url_patterns:
        if isinstance(item, URLResolver):
            yield from _api_patterns(item, prefix + str(item.pattern))
        elif isinstance(item, URLPattern):
            yield prefix + str(item.pattern), item


class ApiWriteEndpointsNeedAuthTests(TestCase):
    """Every API endpoint that changes data refuses anonymous requests."""

    PUBLIC_WRITES = {"/api/register/", "/api/token/", "/api/token/refresh/"}

    def test_anonymous_writes_are_refused(self):
        checked = 0
        for raw, pattern in _api_patterns():
            if not raw.startswith("api/"):
                continue
            view = getattr(pattern.callback, "cls", None)
            if not (view and issubclass(view, APIView)):
                continue
            url = "/" + re.sub(r"\(\?P<[^>]+>[^)]*\)|<[^>]+>", "1", raw)
            url = url.replace("^", "").replace("$", "").replace("\\.", ".")
            url = re.sub(r"\(\?P<format>.*", "", url)
            if "format" in raw or url in self.PUBLIC_WRITES:
                continue
            for method in ("post", "put", "patch", "delete"):
                status = getattr(self.client, method)(url, {}, content_type="application/json").status_code
                self.assertIn(status, (401, 403, 405), f"{method.upper()} {url} -> {status}")
                checked += 1
        self.assertGreater(checked, 50)
