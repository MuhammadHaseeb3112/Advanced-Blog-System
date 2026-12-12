from django.core.cache import cache
from django.db.models import Count, Q
from django.shortcuts import render

from accounts.models import CustomUser
from blog.cache import content_cache_key
from blog.models import BlogPost, Category, Comment


def _home_data():
    published = BlogPost.objects.published()
    return {
        'featured_posts': list(
            published.with_card_stats().order_by('-publish_at', '-created_at')[:8]
        ),
        'trending_posts': list(
            published.select_related('author').trending()[:5]
        ),
        'stats': {
            'posts': published.count(),
            'authors': CustomUser.objects.filter(posts__in=published).distinct().count(),
            'members': CustomUser.objects.count(),
            'comments': Comment.objects.filter(post__in=published).count(),
        },
        'categories': list(
            Category.objects.annotate(
                total=Count('posts', filter=Q(posts__in=published))
            ).filter(total__gt=0).order_by('-total', 'name')
        ),
    }


# =========================================
# HOME PAGE
# =========================================

def home(request):
    # The same for every visitor, so the data is cached as a whole until a
    # post, category or tag changes (versioned key, see blog/cache.py) or 2
    # minutes pass (like and comment counts are not invalidated).
    # The HTML is rendered per request so the CSP nonce stays fresh.
    key = content_cache_key('html:home')
    context = cache.get(key)
    if context is None:
        context = _home_data()
        cache.set(key, context, timeout=60 * 2)

    return render(request, 'home.html', context)
