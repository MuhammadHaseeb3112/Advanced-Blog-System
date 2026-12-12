from django.db import models
from django.utils import timezone

from django.db.models import (

    Count,
    Avg,
    Q,
    F,
    FloatField

)

from django.db.models.functions import (
    Coalesce
)

import re

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import IntegerField, OuterRef, Subquery

SEARCH_CONFIG = "english"


def search_vector():
    """Weighted search document: title (A), short description (B), body (C).

    The same expression is kept up to date in BlogPost.search_document by a
    database trigger (migration 0009), which has the GIN index."""
    return (
        SearchVector("title", weight="A", config=SEARCH_CONFIG)
        + SearchVector("short_description", weight="B", config=SEARCH_CONFIG)
        + SearchVector("content", weight="C", config=SEARCH_CONFIG)
    )


def search_query(text):
    """Every word must match; the last ones also as a prefix ("djan" finds
    "django"). Only letters and digits reach Postgres, so the raw tsquery
    syntax cannot be abused."""
    words = re.findall(r"\w+", text or "")[:8]
    if not words:
        return None
    raw = " & ".join(f"{word}:*" for word in words)
    return SearchQuery(raw, search_type="raw", config=SEARCH_CONFIG)


def _count_subquery(model, fk, field="pk"):
    """COUNT(*) of related rows as a correlated subquery (no row-multiplying joins)."""
    return Coalesce(
        Subquery(
            model.objects.filter(**{fk: OuterRef("pk")})
            .order_by()
            .values(fk)
            .annotate(n=Count(field))
            .values("n")[:1],
            output_field=IntegerField(),
        ),
        0,
    )


# =========================================
# BLOG POST QUERYSET
# =========================================

class BlogPostQuerySet(models.QuerySet):

    # =====================================
    # PUBLISHED POSTS
    # =====================================

    def published(self):

        return self.filter(

            status='published'

            ).filter(

                Q(publish_at__lte=timezone.now()) |

                Q(publish_at__isnull=True)

        )

    # =====================================
    # DRAFT POSTS
    # =====================================

    def drafts(self):

        return self.filter(
            status='draft'
        )

    # =====================================
    # POSTS BY AUTHOR
    # =====================================

    def by_author(self, user):

        return self.filter(
            author=user
        )

    # =====================================
    # TRENDING POSTS
    # =====================================

    def trending(self):

        return self.annotate(

            likes_count=Count(

                'likes',

                distinct=True

            ),

            comments_count=Count(

                'comments',

                distinct=True

            ),

            bookmarks_count=Count(

                'bookmarks',

                distinct=True

            ),

            avg_rating=Coalesce(

                Avg(
                    'comments__rating'
                ),

                0.0,

                output_field=FloatField()

            )

        ).annotate(

            trending_score=(

                F('likes_count') * 3

                +

                F('comments_count') * 5

                +

                F('bookmarks_count') * 4

                +

                F('avg_rating') * 2

                +

                F('views') * 2

            )

        ).order_by(

            '-trending_score',

            '-created_at'

        )

    # =====================================
    # POSTS WITH COMMENTS
    # =====================================

    def with_comments(self):

        return self.annotate(

            total_comments=Count(

                'comments',

                distinct=True

            )

        ).filter(

            total_comments__gt=0

        )

    # =====================================
    # POSTS WITH TOTAL LIKES
    # =====================================

    def with_likes_count(self):

        return self.annotate(

            likes_count=Count(

                'likes',

                distinct=True

            )

        )

    # =====================================
    # POSTS WITH TOTAL COMMENTS
    # =====================================

    def with_comments_count(self):

        return self.annotate(

            comments_count=Count(

                'comments',

                distinct=True

            )

        )

    # =====================================
    # POSTS WITH AVERAGE RATING
    # =====================================

    def with_average_rating(self):

        return self.annotate(

            average_rating=Coalesce(

                Avg(
                    'comments__rating'
                ),

                0.0,

                output_field=FloatField()

            )

        )

    # =====================================
    # GLOBAL SEARCH
    # =====================================

    def search(self, query):
        """PostgreSQL full-text search (GIN index), best matches first.
        Posts whose category or tag name equals the text are included."""

        if not query or not query.strip():

            return self

        text = query.strip()
        tsquery = search_query(text)
        if tsquery is None:
            return self.none()

        from blog.models import BlogPost

        by_name = BlogPost.objects.filter(
            Q(category__name__iexact=text) | Q(tags__name__iexact=text)
        ).values("pk")

        # Matching ids come from the GIN index on search_document.
        matches = BlogPost.objects.filter(search_document=tsquery).values("pk")

        return self.filter(
            Q(pk__in=matches) | Q(pk__in=by_name)
        ).annotate(
            search_rank=SearchRank(F("search_document"), tsquery),
        ).order_by("-search_rank", "-created_at")

    # =====================================
    # FILTER BY CATEGORY
    # =====================================

    def by_category(self, slug):

        if not slug:

            return self

        return self.filter(
            category__slug=slug
        )

    # =====================================
    # FILTER BY TAG
    # =====================================

    def by_tag(self, slug):

        if not slug:

            return self

        return self.filter(
            tags__slug=slug
        ).distinct()

    # =====================================
    # CARD STATS (lists, API, related posts)
    # =====================================

    def with_card_stats(self, bookmarks=False):
        """Author, category and tags loaded up front, plus likes_count,
        comments_count and average_rating computed in SQL subqueries.

        One query for the posts and one for their tags, however many posts
        are shown. Use this for every list instead of optimized(), which
        loads every like, bookmark and comment row.
        """
        from blog.models import BlogPost, Comment

        likes = BlogPost.likes.through
        qs = self.select_related("author", "category").prefetch_related("tags").annotate(
            likes_count=_count_subquery(likes, "blogpost_id"),
            comments_count=_count_subquery(Comment, "post_id"),
            average_rating=Coalesce(
                Subquery(
                    Comment.objects.filter(post_id=OuterRef("pk"))
                    .order_by()
                    .values("post_id")
                    .annotate(a=Avg("rating"))
                    .values("a")[:1],
                    output_field=FloatField(),
                ),
                0.0,
                output_field=FloatField(),
            ),
        )
        if bookmarks:
            qs = qs.annotate(
                bookmarks_count=_count_subquery(BlogPost.bookmarks.through, "blogpost_id")
            )
        return qs

    # =====================================
    # RELATED POSTS
    # =====================================

    def related_to(self, post):
        """Published posts that share the most tags with `post`, then the
        same category, then the newest. Never `post` itself."""
        from blog.models import BlogPost

        tag_ids = list(post.tags.values_list("pk", flat=True))
        shared = BlogPost.tags.through.objects.filter(
            blogpost_id=OuterRef("pk"), tag_id__in=tag_ids
        ).order_by().values("blogpost_id").annotate(n=Count("pk")).values("n")[:1]

        return (
            self.published()
            .exclude(pk=post.pk)
            .with_card_stats()
            .annotate(
                shared_tags=Coalesce(Subquery(shared, output_field=IntegerField()), 0),
                same_category=models.Case(
                    models.When(category_id=post.category_id, then=1),
                    default=0,
                    output_field=IntegerField(),
                ),
            )
            .order_by("-shared_tags", "-same_category", "-created_at")
        )

    # =====================================
    # OPTIMIZED QUERYSET
    # =====================================

    def optimized(self):

        return self.select_related(

            'author',
            'category'

        ).prefetch_related(

            'tags',
            'likes',
            'bookmarks',
            'comments'

        )

    # =====================================
    # LATEST POSTS
    # =====================================

    def latest_posts(self):

        return self.order_by(
            '-created_at'
        )

    # =====================================
    # MOST COMMENTED POSTS
    # =====================================

    def most_commented(self):

        return self.with_comments_count(

        ).order_by(

            '-comments_count',
            '-created_at'

        )

    # =====================================
    # MOST LIKED POSTS
    # =====================================

    def most_liked(self):

        return self.with_likes_count(

        ).order_by(

            '-likes_count',
            '-created_at'

        )

    # =====================================
    # FEATURED POSTS
    # =====================================

    def featured(self):

        return self.published(

        ).with_likes_count(

        ).with_comments_count(

        ).order_by(

            '-likes_count',
            '-comments_count',
            '-created_at'

        )

    # =====================================
    # RECOMMENDED POSTS
    # =====================================

    def recommended(self, post):

        return self.published(

        ).optimized(

        ).exclude(

            id=post.id

        ).filter(

            category=post.category

        ).annotate(

            # =============================
            # SHARED TAGS
            # =============================

            shared_tags=Count(

                'tags',

                filter=Q(
                    tags__in=post.tags.all()
                ),

                distinct=True

            ),

            # =============================
            # ENGAGEMENT
            # =============================

            likes_count=Count(

                'likes',

                distinct=True

            ),

            comments_count=Count(

                'comments',

                distinct=True

            ),

            bookmarks_count=Count(

                'bookmarks',

                distinct=True

            ),

            # =============================
            # AVERAGE RATING
            # =============================

            avg_rating=Coalesce(

                Avg(
                    'comments__rating'
                ),

                0.0,

                output_field=FloatField()

            )

        ).annotate(

            # =============================
            # RECOMMENDATION SCORE
            # =============================

            recommendation_score=(

                F('shared_tags') * 5

                +

                F('likes_count') * 3

                +

                F('comments_count') * 4

                +

                F('bookmarks_count') * 4

                +

                F('avg_rating') * 2

                +

                F('views') * 2

            )

        ).order_by(

            '-recommendation_score',

            '-created_at'

        )


# =========================================
# BLOG POST MANAGER
# =========================================

class BlogPostManager(models.Manager):

    # =====================================
    # DEFAULT QUERYSET
    # =====================================

    def get_queryset(self):

        return BlogPostQuerySet(

            self.model,

            using=self._db

        )

    # =====================================
    # MANAGER METHODS
    # =====================================

    def published(self):

        return self.get_queryset().published()

    def drafts(self):

        return self.get_queryset().drafts()

    def by_author(self, user):

        return self.get_queryset().by_author(user)

    def trending(self):

        return self.get_queryset().trending()

    def with_comments(self):

        return self.get_queryset().with_comments()

    def with_likes_count(self):

        return self.get_queryset().with_likes_count()

    def with_comments_count(self):

        return self.get_queryset().with_comments_count()

    def with_average_rating(self):

        return self.get_queryset().with_average_rating()

    def search(self, query):

        return self.get_queryset().search(query)

    def by_category(self, slug):

        return self.get_queryset().by_category(slug)

    def by_tag(self, slug):

        return self.get_queryset().by_tag(slug)

    def optimized(self):

        return self.get_queryset().optimized()

    def with_card_stats(self, bookmarks=False):

        return self.get_queryset().with_card_stats(bookmarks=bookmarks)

    def related_to(self, post):

        return self.get_queryset().related_to(post)

    def latest_posts(self):

        return self.get_queryset().latest_posts()

    def most_commented(self):

        return self.get_queryset().most_commented()

    def most_liked(self):

        return self.get_queryset().most_liked()

    def featured(self):

        return self.get_queryset().featured()

    def recommended(self, post):

        return self.get_queryset().recommended(
            post
        )