"""RSS 2.0 and Atom feeds of the newest published posts."""
from django.contrib.syndication.views import Feed
from django.urls import reverse
from django.utils.feedgenerator import Atom1Feed

from blog.models import BlogPost


class LatestPostsFeed(Feed):
    title = "MHBlogs"
    description = "New articles on Django, APIs, DevOps and frontend."
    description_template = None

    def link(self):
        return reverse("blog_list")

    def items(self):
        return (
            BlogPost.objects.published()
            .select_related("author", "category")
            .prefetch_related("tags")
            .order_by("-publish_at", "-created_at")[:30]
        )

    def item_title(self, post):
        return post.title

    def item_description(self, post):
        return post.short_description or (post.content or "")[:300]

    def item_link(self, post):
        return post.get_absolute_url()

    def item_pubdate(self, post):
        return post.publish_at or post.created_at

    def item_updateddate(self, post):
        return post.updated_at

    def item_author_name(self, post):
        return post.author.get_full_name() or post.author.username

    def item_categories(self, post):
        names = [tag.name for tag in post.tags.all()]
        if post.category_id:
            names.insert(0, post.category.name)
        return names


class LatestPostsAtomFeed(LatestPostsFeed):
    feed_type = Atom1Feed
    subtitle = LatestPostsFeed.description
