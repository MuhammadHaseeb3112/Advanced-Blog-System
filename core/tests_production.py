"""Tests for the production hardening: roles, rate limits, caching,
search, list query counts, feeds, share images, WebP covers, sockets."""
import re
from unittest import mock

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from blog.models import BlogPost, Comment
from blog.templatetags.blog_extras import reading_minutes
from blog.tests.factories import make_category, make_post, make_tag, make_user


def _png_bytes(width=1600, height=900):
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (width, height), (90, 60, 200)).save(buffer, "PNG")
    return buffer.getvalue()


# =========================================
# ROLES AND PERMISSIONS
# =========================================

class RolePermissionTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = make_user(role="admin", is_staff=True, is_superuser=True)
        self.author = make_user(role="author")
        self.reader = make_user(role="user")
        self.post = make_post(author=self.author)

    def test_role_only_endpoints(self):
        cases = [
            ("/api/admin-only/", self.admin, 200), ("/api/admin-only/", self.author, 403),
            ("/api/admin-only/", self.reader, 403), ("/api/author-only/", self.author, 200),
            ("/api/author-only/", self.reader, 403),
        ]
        for url, user, expected in cases:
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(url).status_code, expected, (url, user.role))

    def test_category_and_tag_writes_need_author_or_admin(self):
        for user, expected in ((self.reader, 403), (self.author, 201), (self.admin, 201)):
            self.client.force_authenticate(user)
            response = self.client.post("/api/categories/", {"name": f"Cat {user.role}"})
            self.assertEqual(response.status_code, expected, user.role)
            response = self.client.post("/api/tags/", {"name": f"Tag {user.role}"})
            self.assertEqual(response.status_code, expected, user.role)

    def test_only_the_author_changes_or_deletes_a_post(self):
        url = f"/api/blogs/{self.post.slug}/"
        other_author = make_user(role="author")
        for user in (self.reader, other_author):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.patch(url, {"title": "Hijack"}).status_code, 403)
            self.assertEqual(self.client.delete(url).status_code, 403)
        self.client.force_authenticate(self.author)
        self.assertEqual(self.client.patch(url, {"title": "Mine"}).status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_only_the_comment_author_edits_a_comment(self):
        comment = Comment.objects.create(post=self.post, author=self.reader, content="Hi", rating=4)
        url = f"/api/comments/{comment.pk}/"
        self.client.force_authenticate(self.author)
        self.assertEqual(self.client.patch(url, {"content": "Edited"}).status_code, 403)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.patch(url, {"content": "Edited"}).status_code, 200)

    def test_personal_post_actions_need_login(self):
        # Used to crash with 500 for visitors: the action's own
        # permission_classes were ignored.
        for url in ("/api/blogs/bookmarks/", "/api/blogs/liked_posts/", "/api/blogs/my_stats/"):
            self.assertEqual(self.client.get(url).status_code, 401, url)

    def test_notifications_are_private(self):
        self.post.likes.add(self.reader)  # notifies the author
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/notifications/").json()["count"], 0)
        self.client.force_authenticate(self.author)
        self.assertEqual(self.client.get("/api/notifications/").json()["count"], 1)

    def test_staff_pages_are_for_superusers(self):
        for path in ("/users/", "/manage-comments/", "/manage-categories/", "/manage-tags/"):
            self.client.force_login(self.author)
            self.assertNotEqual(self.client.get(path).status_code, 200, path)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(path).status_code, 200, path)


# =========================================
# LOGIN RATE LIMITS
# =========================================

class LoginIPRateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def fail(self, email, ip):
        return self.client.post(
            "/accounts/login/", {"username": email, "password": "wrong"}, REMOTE_ADDR=ip
        )

    def test_ten_failures_from_one_ip_block_that_ip_for_every_account(self):
        # Ten different accounts: the per-account limit (axes, 5) never
        # triggers, the per-IP one (10 a minute) does.
        codes = [self.fail(f"user{i}@example.com", "10.1.1.1").status_code for i in range(10)]
        self.assertEqual(codes, [200] * 10)
        response = self.fail("someone-else@example.com", "10.1.1.1")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "60")
        # Another IP is not affected.
        self.assertEqual(self.fail("someone-else@example.com", "10.1.1.2").status_code, 200)

    def test_jwt_endpoint_counts_and_answers_json(self):
        for i in range(10):
            self.client.post("/api/token/", {"email": f"u{i}@example.com", "password": "x"}, REMOTE_ADDR="10.2.2.2")
        response = self.client.post("/api/token/", {"email": "a@example.com", "password": "x"}, REMOTE_ADDR="10.2.2.2")
        self.assertEqual(response.status_code, 429)
        self.assertIn("Too many", response.json()["detail"])

    @override_settings(LOGIN_IP_RATE_LIMIT=(2, 60))
    def test_limit_window_ends(self):
        self.fail("a@example.com", "10.3.3.3")
        self.fail("b@example.com", "10.3.3.3")
        self.assertEqual(self.fail("c@example.com", "10.3.3.3").status_code, 429)
        cache.delete("login-failures:ip:10.3.3.3")  # the minute is over
        self.assertEqual(self.fail("c@example.com", "10.3.3.3").status_code, 200)


# =========================================
# CACHING AND INVALIDATION
# =========================================

class CacheInvalidationTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_home_and_list_show_a_new_post_at_once(self):
        make_post(title="First post")
        self.client.get("/")
        self.client.get("/blogs/")
        make_post(title="Brand new post")
        self.assertContains(self.client.get("/"), "Brand new post")
        self.assertContains(self.client.get("/blogs/"), "Brand new post")

    def test_edit_and_unpublish_update_cached_pages(self):
        post = make_post(title="Old title")
        self.assertContains(self.client.get("/blogs/"), "Old title")
        post.title = "New title"
        post.save()
        page = self.client.get("/blogs/")
        self.assertContains(page, "New title")
        self.assertNotContains(page, "Old title")
        post.status = "draft"
        post.save()
        self.assertNotContains(self.client.get("/blogs/"), "New title")

    def test_api_list_cache_is_invalidated_and_never_shared_with_drafts(self):
        author = make_user(role="author")
        make_post(author=author, title="Public one")
        make_post(author=author, title="Secret draft", status="draft")
        self.client.force_login(author)
        anonymous = self.client_class()
        self.assertEqual(anonymous.get("/api/blogs/").json()["count"], 1)
        make_post(title="Another public")
        self.assertEqual(anonymous.get("/api/blogs/").json()["count"], 2)

    def test_likes_and_comments_do_not_empty_the_caches(self):
        from blog.cache import content_version

        post = make_post()
        reader = make_user()
        before = content_version()
        post.likes.add(reader)
        post.bookmarks.add(reader)
        Comment.objects.create(post=post, author=reader, content="Nice", rating=5)
        self.assertEqual(content_version(), before)
        # The post page itself always shows live counts.
        self.assertContains(self.client.get(f"/blogs/{post.slug}/"), "1 Likes")
        # Cached lists catch up when their short TTL ends.
        cache.clear()
        item = self.client.get("/api/blogs/").json()["results"][0]
        self.assertEqual((item["likes_count"], item["comments_count"]), (1, 1))

    def test_categories_api_cache_respects_the_page(self):
        for i in range(12):
            make_category(f"Category {i:02d}")
        first = self.client.get("/api/categories/").json()
        second = self.client.get("/api/categories/?page=2").json()
        self.assertNotEqual(first["results"][0]["id"], second["results"][0]["id"])

    def test_scheduled_post_appears_when_its_time_comes(self):
        from django.utils import timezone

        from blog.tasks import publish_scheduled_posts

        post = make_post(title="Scheduled one")
        BlogPost.objects.filter(pk=post.pk).update(publish_at=timezone.now() + timezone.timedelta(hours=1))
        cache.clear()
        self.assertNotContains(self.client.get("/blogs/"), "Scheduled one")
        BlogPost.objects.filter(pk=post.pk).update(publish_at=timezone.now() - timezone.timedelta(seconds=5))
        publish_scheduled_posts()
        self.assertContains(self.client.get("/blogs/"), "Scheduled one")


# =========================================
# QUERY COUNTS: no N+1 on list endpoints
# =========================================

class ListQueryCountTests(APITestCase):
    LIST_URLS = [
        "/api/blogs/", "/api/blogs/trending/", "/api/blogs/featured/", "/api/blogs/recommended/",
        "/api/blogs/most_viewed/", "/api/authors/{author}/", "/api/blogs/{slug}/related/",
    ]
    AUTH_URLS = [
        "/api/my-posts/", "/api/published/", "/api/bookmarks/", "/api/liked-posts/",
        "/api/blogs/bookmarks/", "/api/blogs/liked_posts/",
    ]

    def _make_posts(self, count):
        tag = make_tag()
        for _ in range(count):
            post = make_post(author=self.author)
            post.tags.add(tag)
            post.likes.add(self.reader)
            post.bookmarks.add(self.reader)
            Comment.objects.create(post=post, author=self.reader, content="c", rating=4)

    def _queries(self, url):
        cache.clear()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url.format(author=self.author.username, slug=self.slug))
        self.assertEqual(response.status_code, 200, url)
        return len(queries)

    def test_query_count_does_not_grow_with_posts(self):
        self.author = make_user(role="author")
        self.reader = make_user()
        self._make_posts(2)
        self.slug = BlogPost.objects.first().slug
        self.client.force_authenticate(self.reader)
        small = {url: self._queries(url) for url in self.LIST_URLS + self.AUTH_URLS}
        self._make_posts(8)
        large = {url: self._queries(url) for url in self.LIST_URLS + self.AUTH_URLS}
        self.assertEqual(small, large)

    def test_html_list_pages_do_not_grow_either(self):
        self.author = make_user(role="author")
        self.reader = make_user()
        self._make_posts(2)
        self.client.force_login(self.reader)
        pages = ["/", "/blogs/", "/saved-posts/", "/liked-posts/", "/commented-posts/"]

        def count(path):
            cache.clear()
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(path).status_code, 200, path)
            return len(queries)

        small = {p: count(p) for p in pages}
        self._make_posts(8)
        self.assertEqual(small, {p: count(p) for p in pages})

    def test_page_size_is_capped_at_100(self):
        self.author = make_user(role="author")
        for _ in range(105):
            make_post(author=self.author)
        data = self.client.get("/api/blogs/?page_size=500").json()
        self.assertEqual(len(data["results"]), 100)
        self.assertIsNotNone(data["next"])


# =========================================
# FULL-TEXT SEARCH, RELATED POSTS, READING TIME
# =========================================

class SearchAndRelatedTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_full_text_search_ranks_and_matches_prefixes(self):
        best = make_post(title="Caching Django views with Redis", content="Cache all the things.")
        other = make_post(title="Something else", content="A short note that mentions caching once.")
        make_post(title="Unrelated", content="Nothing to see.")
        found = list(BlogPost.objects.published().search("cach"))
        self.assertEqual(found[:2], [best, other])
        self.assertEqual(len(found), 2)
        self.assertEqual(list(BlogPost.objects.search("redis django")), [best])

    def test_search_finds_category_and_tag_names(self):
        category = make_category("DevOps")
        post = make_post(title="Pipelines", category=category)
        self.assertIn(post, BlogPost.objects.search("devops"))
        tag = make_tag("kubernetes")
        tagged = make_post(title="Clusters")
        tagged.tags.add(tag)
        self.assertIn(tagged, BlogPost.objects.search("Kubernetes"))

    def test_search_is_safe_with_tsquery_syntax(self):
        make_post(title="Hello world")
        for text in ["a & | ! ( ) : *", "'; DROP TABLE x; --", "<script>"]:
            list(BlogPost.objects.search(text))
        response = self.client.get("/api/blogs/?search=%27%3B%20%26%26")
        self.assertEqual(response.status_code, 200)

    def test_search_uses_the_gin_index_column(self):
        sql = str(BlogPost.objects.search("django").query)
        self.assertIn("search_document", sql)

    def test_html_and_api_search(self):
        make_post(title="Docker compose tips")
        make_post(title="CSS grid")
        self.assertContains(self.client.get("/blogs/?search=dock"), "Docker compose tips")
        self.assertNotContains(self.client.get("/blogs/?search=dock"), "CSS grid")
        titles = [p["title"] for p in self.client.get("/api/blogs/?search=grid").json()["results"]]
        self.assertEqual(titles, ["CSS grid"])

    def test_related_posts_prefer_shared_tags(self):
        python, django = make_tag("python"), make_tag("django")
        post = make_post()
        post.tags.add(python, django)
        both = make_post(title="Both tags")
        both.tags.add(python, django)
        one = make_post(title="One tag")
        one.tags.add(python)
        make_post(title="No tags")
        draft = make_post(title="Draft", status="draft")
        draft.tags.add(python, django)
        related = list(BlogPost.objects.related_to(post))
        self.assertEqual(related[:2], [both, one])
        self.assertNotIn(post, related)
        self.assertNotIn(draft, related)
        self.assertContains(self.client.get(f"/blogs/{post.slug}/"), "Both tags")

    def test_reading_time(self):
        self.assertEqual(reading_minutes(""), 1)
        self.assertEqual(reading_minutes("word " * 230), 1)
        self.assertEqual(reading_minutes("word " * 231), 2)
        # Markdown symbols are not words; code is read per line.
        self.assertEqual(reading_minutes("## Title\n- one\n- two"), 1)
        code = "```\n" + "x = 1\n" * 100 + "```"
        self.assertEqual(reading_minutes(code), 2)


# =========================================
# FEEDS, SHARE IMAGES, WEBP COVERS
# =========================================

class FeedAndImageTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_rss_and_atom_feeds_list_published_posts(self):
        make_post(title="In the feed")
        make_post(title="Not yet", status="draft")
        for url, content_type in (("/feed/rss/", "application/rss+xml"), ("/feed/atom/", "application/atom+xml")):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response["Content-Type"].startswith(content_type))
            self.assertContains(response, "In the feed")
            self.assertNotContains(response, "Not yet")
        self.assertContains(self.client.get("/"), 'type="application/rss+xml"')

    def test_post_without_cover_gets_a_generated_share_image(self):
        post = make_post(title="No cover here")
        page = self.client.get(f"/blogs/{post.slug}/").content.decode()
        self.assertIn(f'property="og:image" content="http://testserver/blogs/{post.slug}/og.png"', page)
        self.assertIn('property="article:published_time"', page)
        image = self.client.get(f"/blogs/{post.slug}/og.png")
        self.assertEqual(image["Content-Type"], "image/png")
        self.assertTrue(b"".join(image.streaming_content).startswith(b"\x89PNG"))

    def test_cover_gets_webp_copies_with_size_and_lazy_loading(self):
        post = make_post(title="With cover")
        with self.captureOnCommitCallbacks(execute=True):
            post.featured_image = SimpleUploadedFile("cover.png", _png_bytes(), content_type="image/png")
            post.save()
        post.refresh_from_db()
        self.assertEqual((post.featured_image_width, post.featured_image_height), (1600, 900))
        widths = [w for w, _h, _name in post.image_renditions["sizes"]]
        self.assertEqual(widths, [480, 960, 1440])
        page = self.client.get("/blogs/").content.decode()
        picture = re.search(r"<picture.*?</picture>", page, re.S).group(0)
        self.assertIn('type="image/webp"', picture)
        self.assertIn("480w", picture)
        self.assertIn('width="1600" height="900"', picture)
        self.assertIn('loading="lazy"', picture)
        detail = self.client.get(f"/blogs/{post.slug}/").content.decode()
        self.assertIn('fetchpriority="high"', re.search(r"<picture.*?</picture>", detail, re.S).group(0))


# =========================================
# WEBSOCKETS
# =========================================

class NotificationSocketTests(TransactionTestCase):
    def test_visitors_are_refused_with_a_code_that_stops_reconnects(self):
        from core.asgi import application

        async def scenario():
            communicator = WebsocketCommunicator(application, "/ws/notifications/")
            connected, _ = await communicator.connect()
            output = await communicator.receive_output(timeout=2)
            await communicator.disconnect()
            return connected, output

        connected, output = async_to_sync(scenario)()
        self.assertTrue(connected)
        self.assertEqual(output, {"type": "websocket.close", "code": 4401})


# =========================================
# MONITORING
# =========================================

class MonitoringTests(TestCase):
    def test_request_id_is_returned_and_kept_from_the_proxy(self):
        response = self.client.get("/robots.txt", HTTP_X_REQUEST_ID="abc-123-def-456")
        self.assertEqual(response["X-Request-ID"], "abc-123-def-456")
        generated = self.client.get("/robots.txt", HTTP_X_REQUEST_ID="bad id!")["X-Request-ID"]
        self.assertRegex(generated, r"^[0-9a-f]{32}$")

    def test_request_log_line_has_the_request_id(self):
        with self.assertLogs("mhblogs.request", "INFO") as logs:
            self.client.get("/blogs/", HTTP_X_REQUEST_ID="trace-0000-1111")
        record = logs.records[-1]
        self.assertEqual((record.status, record.path, record.method), (200, "/blogs/", "GET"))
        self.assertEqual(record.request_id, "trace-0000-1111")

    def test_health_checks_redis_when_enabled(self):
        with override_settings(HEALTH_CHECK_REDIS=True), \
                mock.patch("redis.Redis.ping", side_effect=ConnectionError("down")), \
                self.assertLogs("core.health", "ERROR"):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["checks"]["redis"], "error")
