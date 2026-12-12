from django.db.models.signals import (

    pre_save,
    post_save,
    post_delete,
    m2m_changed

)

from django.dispatch import receiver

from django.utils.text import slugify

from django.core.cache import cache  # noqa: F401

from .cache import bump_content_version

from .models import (

    BlogPost,
    Notification,
    Category,
    Tag

)

# =========================================
# CACHE CLEAR FUNCTION
# =========================================

def clear_blog_cache():
    """Invalidate every cached list/page/API response about posts.

    Bumps the content version (blog/cache.py) instead of flushing Redis,
    so sessions-independent caches such as dashboard analytics survive.
    """
    bump_content_version()


# =========================================
# AUTO SLUG GENERATION
# =========================================

@receiver(pre_save, sender=BlogPost)
def create_blog_slug(sender, instance, *args, **kwargs):

    # =====================================
    # ONLY CREATE SLUG IF EMPTY
    # =====================================

    if not instance.slug:

        # SlugField holds 50 characters; leave room for a "-N" suffix.
        base_slug = slugify(
            instance.title
        )[:44].rstrip('-') or 'post'

        unique_slug = base_slug

        counter = 1

        # =================================
        # UNIQUE SLUG GENERATION
        # =================================

        while BlogPost.objects.filter(
            slug=unique_slug
        ).exists():

            unique_slug = f'{base_slug}-{counter}'

            counter += 1

        instance.slug = unique_slug

# =========================================
# BLOG CACHE INVALIDATION
# =========================================

@receiver(post_save, sender=BlogPost)
def clear_cache_on_blog_save(

    sender,

    instance,

    **kwargs

):

    clear_blog_cache()

# =========================================
# BLOG DELETE CACHE INVALIDATION
# =========================================

@receiver(post_delete, sender=BlogPost)
def clear_cache_on_blog_delete(

    sender,

    instance,

    **kwargs

):

    clear_blog_cache()

# =========================================
# CATEGORY CACHE INVALIDATION
# =========================================

@receiver(post_save, sender=Category)
def clear_cache_on_category_save(

    sender,

    instance,

    **kwargs

):

    clear_blog_cache()

# =========================================
# TAG CACHE INVALIDATION
# =========================================

@receiver(post_save, sender=Tag)
def clear_cache_on_tag_save(

    sender,

    instance,

    **kwargs

):

    clear_blog_cache()

# =========================================
# TAG RELATION CACHE INVALIDATION
# =========================================

@receiver(

    m2m_changed,

    sender=BlogPost.tags.through

)
def clear_cache_on_tags_change(

    sender,

    instance,

    **kwargs

):

    clear_blog_cache()

# =========================================
# LIKE NOTIFICATIONS
# =========================================

@receiver(m2m_changed, sender=BlogPost.likes.through)
def create_like_notification(

    sender,

    instance,

    action,

    pk_set,

    **kwargs

):

    # =====================================
    # AFTER USER LIKES POST
    # =====================================

    if action == 'post_add':

        for user_id in pk_set:

            # =================================
            # PREVENT SELF NOTIFICATIONS
            # =================================

            if instance.author.id != user_id:

                # =============================
                # PREVENT DUPLICATE NOTIFICATION
                # =============================

                already_exists = Notification.objects.filter(

                    sender_id=user_id,

                    receiver=instance.author,

                    post=instance,

                    notification_type='like'

                ).exists()

                if not already_exists:

                    Notification.objects.create(

                        sender_id=user_id,

                        receiver=instance.author,

                        post=instance,

                        notification_type='like'

                    )

    # =====================================
    # REMOVE NOTIFICATION AFTER UNLIKE
    # =====================================

    if action == 'post_remove':

        for user_id in pk_set:

            Notification.objects.filter(

                sender_id=user_id,

                receiver=instance.author,

                post=instance,

                notification_type='like'

            ).delete()


# =========================================
# MORE CACHE INVALIDATION
# =========================================
# Deleting a category or tag changes lists right away. Likes, bookmarks and
# comments deliberately do NOT invalidate: on a busy site they happen every
# second and would empty every cache. Their counts in cached lists are at
# most a couple of minutes old (short TTLs); the post page itself is live.

for _model in (Category, Tag):
    post_delete.connect(bump_content_version, sender=_model, dispatch_uid=f"bump-del-{_model.__name__}")


# =========================================
# WEBP COVER IMAGES
# =========================================

@receiver(post_save, sender=BlogPost, dispatch_uid="blog-post-webp")
def make_webp_covers(sender, instance, raw=False, **kwargs):
    from django.db import transaction

    from .images import build_renditions, needs_renditions

    if raw or not needs_renditions(instance):
        return
    transaction.on_commit(lambda: build_renditions(instance))


# =========================================
# FAILED LOGINS PER IP (core/security.py)
# =========================================

from django.contrib.auth.signals import user_login_failed  # noqa: E402

from core.security import record_failed_login  # noqa: E402

user_login_failed.connect(record_failed_login, dispatch_uid="login-failures-per-ip")
