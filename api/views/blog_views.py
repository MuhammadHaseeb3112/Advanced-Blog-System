from django.db.models import F, Q
from django.utils import timezone
from django.core.cache import cache

from blog.cache import content_cache_key
from rest_framework.views import APIView
from django.db.models import Sum, Count
from rest_framework.decorators import action

from django.db.models import (
    Prefetch
)

from django_filters.rest_framework import (
    DjangoFilterBackend
)

from rest_framework import (

    viewsets,

)


from rest_framework.permissions import (

    IsAuthenticated,
    IsAuthenticatedOrReadOnly,

)

from rest_framework.response import (
    Response
)

from blog.models import (

    BlogPost,
    Comment,
    Category,
    Tag,
    Notification,

)

from api.serializers.blog_serializers import (

    BlogListSerializer,
    BlogDetailSerializer,
    BlogCreateUpdateSerializer,
    CommentSerializer,
    CategorySerializer,
    TagSerializer,
    NotificationSerializer,
    AuthorSerializer,


)

from api.permissions.custom_permissions import (

    IsAuthorOrReadOnly,
    IsAdminOrAuthorRole,

)

from api.pagination.custom_pagination import (
    CustomPagination
)

from api.filters.blog_filters import (
    BlogPostFilter
)

from api.filters.search import FullTextSearchFilter, SearchAwareOrderingFilter



from accounts.models import CustomUser




class AuthorProfileAPIView(APIView):

    permission_classes = [
        IsAuthenticatedOrReadOnly
    ]

    def get(self, request, username):

        try:

            author = CustomUser.objects.get(
                username=username
            )

        except CustomUser.DoesNotExist:

            return Response({

                "success": False,
                "message": "Author not found"

            }, status=404)

        posts = BlogPost.objects.published().filter(
            author=author
        )
        totals = posts.aggregate(count=Count('id'), total=Sum('views'))

        paginator = CustomPagination()
        page = paginator.paginate_queryset(
            posts.with_card_stats().order_by('-created_at', '-id'),
            request,
            view=self,
        )
        serializer = BlogListSerializer(
            page,
            many=True,
            context={
                'request': request
            }
        )

        return Response({

            "success": True,

            "author": AuthorSerializer(
                author
            ).data,

            "posts_count": totals['count'],

            "total_views": totals['total'] or 0,

            "next": paginator.get_next_link(),

            "previous": paginator.get_previous_link(),

            "posts": serializer.data

        })


# =========================================
# BLOG POST VIEWSET
# =========================================

class BlogPostViewSet(
    viewsets.ModelViewSet
):


    pagination_class = CustomPagination

    filter_backends = [

        DjangoFilterBackend,
        FullTextSearchFilter,
        SearchAwareOrderingFilter,

    ]

    filterset_class = BlogPostFilter

    search_fields = [

        'title',
        'content',
        'short_description',

    ]

    ordering_fields = [

        'created_at',
        'views',
        'title',

    ]

    ordering = [

        '-created_at'

    ]


    lookup_field = "slug"
    lookup_url_kwarg = "slug"
    lookup_value_regex = r"[-a-zA-Z0-9_]+"

    # =====================================
    # DYNAMIC PERMISSIONS
    # =====================================

    def get_permissions(self):

        # CREATE / UPDATE / DELETE
        if self.action in [

            'create',
            'update',
            'partial_update',
            'destroy',

        ]:

            return [

                IsAuthenticated(),
                IsAdminOrAuthorRole(),
                IsAuthorOrReadOnly(),

            ]

        # Extra actions that set their own permission_classes
        # (like, bookmark, bookmarks, liked_posts, my_stats).
        action_handler = getattr(self, self.action, None) if self.action else None
        action_permissions = getattr(action_handler, 'kwargs', {}).get('permission_classes')
        if action_permissions:
            return [permission() for permission in action_permissions]

        # READ ONLY
        return [

            IsAuthenticatedOrReadOnly()

        ]

    def get_queryset(self):

        if self.action == 'list':
            # Lists need only counts, computed in SQL (see with_card_stats).
            return BlogPost.objects.with_card_stats().filter(
                self._visible_posts_filter()
            )

        if self.action in ('like', 'bookmark', 'related', 'update', 'partial_update', 'destroy'):
            # These only need the post itself.
            return BlogPost.objects.select_related('author').filter(
                self._visible_posts_filter()
            )

        # Detail: counts from SQL, comments with their authors; likes and
        # bookmarks are not loaded row by row (is_liked is one EXISTS).
        return BlogPost.objects.with_card_stats(bookmarks=True).prefetch_related(

            Prefetch(
                'comments',
                queryset=Comment.objects.select_related(
                    'author'
                )
            ),

        ).filter(
            self._visible_posts_filter()
        )

    def _visible_posts_filter(self):
        # Published posts are public; drafts and scheduled posts
        # are only visible to their author and to admins.
        user = self.request.user
        published = Q(status='published') & (
            Q(publish_at__lte=timezone.now()) | Q(publish_at__isnull=True)
        )
        if not user.is_authenticated:
            return published
        if user.role == 'admin' or user.is_superuser:
            return Q()
        return published | Q(author=user)

    # =====================================
    # DYNAMIC SERIALIZERS
    # =====================================

    def get_serializer_class(self):

        if self.action == 'list':

            return BlogListSerializer

        elif self.action in [

            'create',
            'update',
            'partial_update',

        ]:

            return BlogCreateUpdateSerializer

        return BlogDetailSerializer

    # =====================================
    # SAVE AUTHOR AUTOMATICALLY
    # =====================================

    def perform_create(self, serializer):

        serializer.save(
            author=self.request.user
    )

    def perform_update(self, serializer):

        serializer.save()
    
    def perform_destroy(self, instance):

        instance.delete()

    # =====================================
    # INCREASE VIEW COUNT
    # =====================================

    def retrieve(
        self,
        request,
        *args,
        **kwargs
    ):

        instance = self.get_object()

        # A plain UPDATE: saving the post would invalidate every cache.
        BlogPost.objects.filter(pk=instance.pk).update(views=F('views') + 1)
        instance.views += 1

        serializer = self.get_serializer(
            instance
        )

        return Response(
            serializer.data
        )

    # =====================================
    # LIKE TOGGLE
    # =====================================

    @action(

        detail=True,

        methods=['post'],

        permission_classes=[IsAuthenticated]

    )

    def like(
        self,
        request,
        slug=None
    ):

        post = self.get_object()

        user = request.user

        if post.likes.filter(
            id=user.id
        ).exists():

            post.likes.remove(user)

            liked = False

            message = 'Post unliked'

        else:

            post.likes.add(user)

            liked = True

            message = 'Post liked'

        return Response({

            'success': True,
            'liked': liked,
            'likes_count': post.likes.count(),
            'message': message,

        })

    # =====================================
    # BOOKMARK TOGGLE
    # =====================================

    @action(

        detail=True,

        methods=['post'],

        permission_classes=[IsAuthenticated]

    )

    def bookmark(
        self,
        request,
        slug=None
    ):

        post = self.get_object()

        user = request.user

        if post.bookmarks.filter(
            id=user.id
        ).exists():

            post.bookmarks.remove(user)

            bookmarked = False

            message = 'Bookmark removed'

        else:

            post.bookmarks.add(user)

            bookmarked = True

            message = 'Post bookmarked'

        return Response({

            'success': True,
            'bookmarked': bookmarked,
            'bookmarks_count': (
                post.bookmarks.count()
            ),
            'message': message,

        })

    # =====================================
    # TRENDING POSTS
    # =====================================

    @action(
    detail=False,
    methods=['get']
)
    def trending(self, request):

        posts = BlogPost.objects.published().with_card_stats().order_by(
            '-views', '-created_at'
        )[:5]

        serializer = BlogListSerializer(
            posts,
            many=True,
            context={
            'request': request
            }
        )

        return Response({
            'success': True,
            'count': len(serializer.data),
            'results': serializer.data
        })


    @action(
    detail=False,
    methods=['get']
    )
    def most_viewed(self, request):

        cache_key = content_cache_key("api:most_viewed")
        cached_data = cache.get(cache_key)

        if cached_data is not None:
            return Response({
                "cached": True,
                "results": cached_data
            })

        posts = BlogPost.objects.published().with_card_stats().order_by(
            "-views", "-created_at"
        )[:10]

        data = BlogListSerializer(
            posts,
            many=True,
            context={'request': request}
        ).data

        cache.set(
            cache_key,
            data,
            timeout=60 * 15
        )

        return Response({
            "cached": False,
            "results": data
        })


    @action(
        detail=False,
        methods=['get']
    )
    def recommended(self, request):

        posts = BlogPost.objects.published().with_card_stats().order_by(
            '-likes_count',
            '-views'
        )[:10]

        serializer = BlogListSerializer(
            posts,
            many=True,
            context={'request': request}
        )

        return Response(serializer.data)


    @action(
        detail=False,
        methods=['get'],
        permission_classes=[IsAuthenticated]
    )
    def my_stats(self, request):

        posts = BlogPost.objects.filter(
            author=request.user
        )

        return Response({

            "total_posts": posts.count(),

            "published_posts":
            posts.filter(
                status="published"
            ).count(),

            "draft_posts":
            posts.filter(
                status="draft"
            ).count(),

            "total_views":
            sum(
                post.views
                for post in posts
            ),

        })

    @action(
        detail=False,
        methods=['get']
    )
    def dashboard_analytics(self, request):

        data = cache.get(
            "dashboard_analytics"
        )

        if not data:

            return Response({

                "success": False,
                "message":
                "Analytics cache not available"

            })

        return Response({

            "success": True,
            "cached": True,
            "data": data

        })

    @action(
        detail=False,
        methods=['get'],
        permission_classes=[IsAuthenticated]
    )
    def bookmarks(self, request):

        posts = BlogPost.objects.with_card_stats().filter(
            bookmarks=request.user
        ).order_by('-created_at', '-id')

        return self._paginated(posts)


    @action(
        detail=False,
        methods=['get'],
        permission_classes=[IsAuthenticated]    
    )
    def liked_posts(self, request):

        posts = BlogPost.objects.with_card_stats().filter(
            likes=request.user
        ).order_by('-created_at', '-id')

        return self._paginated(posts)

    def _paginated(self, queryset):
        page = self.paginate_queryset(queryset)
        serializer = BlogListSerializer(
            page,
            many=True,
            context={'request': self.request}
        )
        return self.get_paginated_response(serializer.data)


    @action(
    detail=False,
    methods=['get']
)
    def featured(self, request):

        posts = BlogPost.objects.published().with_card_stats().order_by(
            '-views', '-created_at'
        )[:5]

        serializer = BlogListSerializer(
        posts,
        many=True,
        context={'request': request}
    )

        return Response({
        "success": True,
        "count": len(serializer.data),
        "results": serializer.data
    })


    @action(
    detail=True,
    methods=['get'],
    url_path='related',
    url_name='related'
)
    def related(self, request, slug=None):

        post = self.get_object()

        posts = BlogPost.objects.related_to(post)[:5]

        serializer = BlogListSerializer(
            posts,
            many=True,
            context={
                'request': request
            }
        )

        return Response({
            "success": True,
            "count": len(serializer.data),
            "results": serializer.data
        })


    def list(self, request, *args, **kwargs):

        # Only anonymous lists are shared: signed-in users can also see
        # their own drafts (and admins every draft), so theirs are never
        # cached. The key carries the content version, so any write to
        # posts, comments, likes, categories or tags invalidates it.
        if request.user.is_authenticated:
            return super().list(request, *args, **kwargs)

        cache_key = content_cache_key("api:blogs", request.get_full_path())
        cached_data = cache.get(cache_key)

        if cached_data is not None:
            return Response(cached_data)

        response = super().list(
            request,
            *args,
            **kwargs
        )

        # Short: like and comment counts in the list are not invalidated.
        cache.set(
            cache_key,
            response.data,
            timeout=60 * 2
        )

        return response


# =========================================
# COMMENT VIEWSET
# =========================================

class CommentViewSet(
    viewsets.ModelViewSet
):

    serializer_class = CommentSerializer

    permission_classes = [

        IsAuthenticatedOrReadOnly,
        IsAuthorOrReadOnly,

    ]

    pagination_class = CustomPagination

    def get_queryset(self):

        return Comment.objects.select_related(

            'author',
            'post',

        ).all()

    def perform_create(self, serializer):


        serializer.save(
        author=self.request.user
        )

    

    

# =========================================
# CATEGORY VIEWSET
# =========================================

class CategoryViewSet(
    viewsets.ModelViewSet
):

    queryset = Category.objects.order_by('name')

    serializer_class = CategorySerializer

    pagination_class = CustomPagination

    def get_permissions(self):

        if self.action in [

            'create',
            'update',
            'partial_update',
            'destroy',

        ]:

            return [

                IsAuthenticated(),
                IsAdminOrAuthorRole(),

            ]

        return [

            IsAuthenticatedOrReadOnly()

        ]

    def perform_create(self, serializer):


        serializer.save()

    def perform_update(self, serializer):


        serializer.save()

    def perform_destroy(self, instance):


        instance.delete()



    def list(self, request, *args, **kwargs):

        cache_key = content_cache_key("api:categories", request.get_full_path())

        cached_data = cache.get(cache_key)

        if cached_data is not None:
            return Response(cached_data)

        response = super().list(
            request,
            *args,
            **kwargs
        )

        cache.set(
            cache_key,
            response.data,
        timeout=60 * 60
        )

        return response


# =========================================
# TAG VIEWSET
# =========================================

class TagViewSet(
    viewsets.ModelViewSet
):

    queryset = Tag.objects.order_by('name')

    serializer_class = TagSerializer

    pagination_class = CustomPagination

    def get_permissions(self):

        if self.action in [

            'create',
            'update',
            'partial_update',
            'destroy',

        ]:

            return [

                IsAuthenticated(),
                IsAdminOrAuthorRole(),

            ]

        return [

            IsAuthenticatedOrReadOnly()

        ]
    

    def perform_create(self, serializer):


        serializer.save()
    
    def perform_update(self, serializer):


        serializer.save()

    def perform_destroy(self, instance):


        instance.delete()



    def list(self, request, *args, **kwargs):

        cache_key = content_cache_key("api:tags", request.get_full_path())

        cached_data = cache.get(cache_key)

        if cached_data is not None:
            return Response(cached_data)

        response = super().list(
            request,
            *args,
            **kwargs
        )

        cache.set(
            cache_key,
            response.data,
            timeout=60 * 60
        )

        return response

# =========================================
# NOTIFICATION VIEWSET
# =========================================

class NotificationViewSet(
    viewsets.ReadOnlyModelViewSet
):

    serializer_class = NotificationSerializer

    permission_classes = [
        IsAuthenticated
    ]

    pagination_class = CustomPagination

    def get_queryset(self):

        return Notification.objects.select_related(

            'sender',
            'post',

        ).filter(

            receiver=self.request.user

        ).order_by(

            '-created_at'

        )

    # =====================================
    # MARK AS READ
    # =====================================

    @action(

        detail=True,

        methods=['post']

    )

    def mark_as_read(
        self,
        request,
        pk=None
    ):

        notification = self.get_object()

        notification.is_read = True

        notification.save()

        return Response({

            'success': True,
            'message': 'Notification marked as read',

        })

    # =====================================
    # MARK ALL AS READ
    # =====================================

    @action(

        detail=False,

        methods=['post']

    )

    def mark_all_as_read(
        self,
        request
    ):

        self.get_queryset().update(
            is_read=True
        )

        return Response({

            'success': True,
            'message': (
                'All notifications marked as read'
            )

        })
    




