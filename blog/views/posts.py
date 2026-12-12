"""Public post pages: list with search, detail, category and tag pages."""
from django.core.cache import cache
from django.db.models import F, Prefetch
from django.utils.functional import SimpleLazyObject

from blog.cache import content_cache_key, content_version
from blog.models import Comment
from django.shortcuts import (

    render,
    get_object_or_404

)


from django.views.generic import (

    ListView,
    DetailView

)



from django.core.paginator import (
    Paginator
)

from blog.models import (

    BlogPost,
    Category,
    Tag,


)









class BlogListView(
    ListView
):

    model = BlogPost

    template_name = 'blog/blog_list.html'

    context_object_name = 'posts'

    paginate_by = 9

    def get_queryset(self):

        search = self.request.GET.get('search', '').strip()
        category = self.request.GET.get('category', '').strip()
        tag = self.request.GET.get('tag', '').strip()

        # Counts come from SQL subqueries (with_card_stats), tags from one
        # prefetch query. Querysets are lazy: when the cached results grid
        # is used, only the COUNT for the pager runs.
        queryset = BlogPost.objects.published().with_card_stats()

        if category:
            queryset = queryset.by_category(category)

        if tag:
            queryset = queryset.by_tag(tag)

        if search:
            # Full-text search, ordered by relevance.
            return queryset.search(search)

        return queryset.order_by('-created_at', '-id')

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context['categories'] = _cached_names(Category, 'categories')
        context['tags'] = _cached_names(Tag, 'tags')
        context['search_query'] = self.request.GET.get('search', '')
        context['selected_category'] = self.request.GET.get('category', '')
        context['selected_tag'] = self.request.GET.get('tag', '')
        context['results_count'] = context['paginator'].count
        # Key for the {% cache %} fragment around the results grid.
        context['content_version'] = content_version()

        return context


def _cached_names(model, name):
    """All categories or tags as a list, cached until content changes."""
    key = content_cache_key(f"html:{name}")
    items = cache.get(key)
    if items is None:
        items = list(model.objects.order_by('name'))
        cache.set(key, items, timeout=60 * 60)
    return items


# =========================================
# BLOG DETAIL VIEW
# =========================================

class BlogDetailView(
    DetailView
):

    model = BlogPost

    template_name = 'blog/blog_detail.html'

    context_object_name = 'post'

    slug_field = 'slug'

    slug_url_kwarg = 'slug'

    def get_queryset(self):

        return BlogPost.objects.published().with_card_stats(
            bookmarks=True
        ).prefetch_related(
            Prefetch(
                'comments',
                queryset=Comment.objects.select_related('author').order_by('-created_at'),
            )
        )

    # =====================================
    # UNIQUE VIEW COUNTER
    # =====================================

    def get_object(self, queryset=None):

        obj = super().get_object(queryset)

        viewed_posts = self.request.session.get('viewed_posts', [])

        if obj.id not in viewed_posts:

            BlogPost.objects.filter(id=obj.id).update(views=F('views') + 1)
            # Show the new count without reloading the whole post.
            obj.views += 1

            viewed_posts.append(obj.id)
            self.request.session['viewed_posts'] = viewed_posts[-200:]

        return obj

    # =====================================
    # RELATED POSTS
    # =====================================

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        post = self.object

        def related():
            # Only runs when the cached related-posts fragment is missing.
            posts = list(BlogPost.objects.related_to(post)[:4])
            if not posts:
                posts = list(BlogPost.objects.published().exclude(pk=post.pk)
                             .with_card_stats().order_by('-views')[:4])
            return posts

        context['related_posts'] = SimpleLazyObject(related)
        context['content_version'] = content_version()

        return context


# =========================================
# CATEGORY POSTS
# =========================================

def category_posts(request, slug):

    category = get_object_or_404(

        Category,

        slug=slug

    )

    posts = BlogPost.objects.published(
    ).with_card_stats(
    ).filter(

        category=category

    )

    # =====================================
    # SEARCH INSIDE CATEGORY
    # =====================================

    search = request.GET.get(
        'search'
    )

    if search:

        search = search.strip()

        posts = posts.filter(

            title__icontains=search

        )

    # =====================================
    # TAG FILTER
    # =====================================

    tag = request.GET.get(
        'tag'
    )

    if tag:

        posts = posts.by_tag(
            tag
        )

    posts = posts.distinct()

    paginator = Paginator(

        posts,
        9

    )

    page_number = request.GET.get(
        'page'
    )

    page_obj = paginator.get_page(
        page_number
    )

    context = {

        'category': category,

        'posts': page_obj,

        'page_obj': page_obj,

        'tags': Tag.objects.all(),

        'search_query': search,

        'selected_tag': tag,

        'results_count': paginator.count,

    }

    return render(

        request,

        'blog/category_posts.html',

        context

    )


# =========================================
# TAG POSTS
# =========================================

def tag_posts(request, slug):

    tag = get_object_or_404(

        Tag,

        slug=slug

    )

    posts = BlogPost.objects.published(
    ).with_card_stats(
    ).filter(

        tags=tag

    ).distinct()

    # =====================================
    # SEARCH INSIDE TAG
    # =====================================

    search = request.GET.get(
        'search'
    )

    if search:

        search = search.strip()

        posts = posts.filter(

            title__icontains=search

        )

    paginator = Paginator(

        posts,
        9

    )

    page_number = request.GET.get(
        'page'
    )

    page_obj = paginator.get_page(
        page_number
    )

    context = {

        'tag': tag,

        'posts': page_obj,

        'page_obj': page_obj,

        'search_query': search,

        'results_count': paginator.count,

    }

    return render(

        request,

        'blog/tag_posts.html',

        context

    )


# =========================================
# AJAX BOOKMARK SYSTEM
# =========================================


# =========================================
# SHARE IMAGE (Open Graph)
# =========================================

def post_og_image(request, slug):
    """1200x630 share image for a post without a cover (blog/og.py)."""
    from django.core.files.storage import default_storage
    from django.http import FileResponse

    from blog.og import get_or_create_og_image

    post = get_object_or_404(
        BlogPost.objects.published().select_related('author', 'category'),
        slug=slug,
    )
    name = get_or_create_og_image(post)
    response = FileResponse(default_storage.open(name, 'rb'), content_type='image/png')
    response['Cache-Control'] = 'public, max-age=86400'
    return response
