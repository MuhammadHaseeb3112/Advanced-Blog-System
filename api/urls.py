from django.conf import settings
from django.urls import path, include
from django.views.decorators.csp import csp_override


from rest_framework.routers import DefaultRouter

from rest_framework_simplejwt.views import (
    TokenRefreshView,
)

from api.views.auth_views import (
    RegisterAPIView,
    LogoutAPIView,
    CustomTokenObtainPairView,
)

from api.views.user_views import (

    UserAPIView,
    AdminOnlyAPIView,
    AuthorOnlyAPIView,
    ProfileView,
    ProfileUpdateAPIView,
    ChangePasswordAPIView,

)
from api.views.blog_views import (

    BlogPostViewSet,
    CommentViewSet,
    CategoryViewSet,
    TagViewSet,
    NotificationViewSet,
    AuthorProfileAPIView,


)

from api.views.dashboard_views import (

    DashboardAPIView,
    MyPostsAPIView,
    DraftPostsAPIView,
    PublishedPostsAPIView,

    BookmarkedPostsAPIView,
    LikedPostsAPIView,
    AnalyticsAPIView,
)


from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

from rest_framework import permissions
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication

from drf_yasg.views import get_schema_view

from drf_yasg import openapi


schema_view = get_schema_view(

    openapi.Info(

        title="MHBlogs API",

        default_version='v1',

        description="REST API for MHBlogs",

    ),

    # Staff only, like the drf-spectacular docs (SPECTACULAR_SETTINGS).
    public=False,

    permission_classes=[permissions.IsAdminUser],

    authentication_classes=[SessionAuthentication, JWTAuthentication],

)


def docs_view(view):
    """API docs pages load Swagger/ReDoc from a CDN with inline setup code."""
    return csp_override(settings.API_DOCS_CSP)(view)


# =========================================
# ROUTER
# =========================================

router = DefaultRouter()

router.register(
    r'blogs',
    BlogPostViewSet,
    basename='blogs'
)

router.register(
    r'comments',
    CommentViewSet,
    basename='comments'
)

router.register(
    r'categories',
    CategoryViewSet,
    basename='categories'
)

router.register(
    r'tags',
    TagViewSet,
    basename='tags'
)

router.register(
    r'notifications',
    NotificationViewSet,
    basename='notifications'
)

# =========================================
# URLS
# =========================================

urlpatterns = [

    # =====================================
    # AUTH
    # =====================================

    path(
        'token/',
        CustomTokenObtainPairView.as_view(),
        name='token_obtain_pair'
    ),

    path(
        'token/refresh/',
        TokenRefreshView.as_view(),
        name='token_refresh'
    ),

    path(
        'register/',
        RegisterAPIView.as_view(),
        name='register_api'
    ),

    path(
        'logout/',
        LogoutAPIView.as_view(),
        name='logout_api'
    ),

    # =====================================
    # USER
    # =====================================

    path(
        'user/',
        UserAPIView.as_view(),
        name='user_api'
    ),

    path(
        'profile/',
        ProfileView.as_view(),
        name='profile'
    ),

    path(
    'profile/update/',
    ProfileUpdateAPIView.as_view(),
    name='profile_update'
),

    path('change-password/', ChangePasswordAPIView.as_view(), name='change-password'),

    # =====================================
    # ROLE BASED
    # =====================================

    path(
        'admin-only/',
        AdminOnlyAPIView.as_view(),
        name='admin_only'
    ),

    path(
        'author-only/',
        AuthorOnlyAPIView.as_view(),
        name='author_only'
    ),


   # =====================================
    # DASHBOARD
    # =====================================

    path(
    'dashboard/',
    DashboardAPIView.as_view(),
    name='dashboard_api'
    ),

    path(
    'my-posts/',
    MyPostsAPIView.as_view(),
    name='my_posts_api'
    ),

    path(
    'drafts/',
    DraftPostsAPIView.as_view(),
    name='draft_posts_api'
    ),

    path(
    'published/',
    PublishedPostsAPIView.as_view(),
    name='published_posts_api'  
    ),


    path(
    'bookmarks/',
    BookmarkedPostsAPIView.as_view(),
    name='bookmarked_posts_api'
    ),

    path(
    'liked-posts/',
    LikedPostsAPIView.as_view(),
    name='liked_posts_api'
    ),

    path(
    'analytics/',
    AnalyticsAPIView.as_view(),
    name='analytics_api'
    ),


    path(
    'authors/<str:username>/',
    AuthorProfileAPIView.as_view(),
    name='author_profile_api'
),

 path(

        'swagger/',

        docs_view(schema_view.with_ui(
            'swagger',
            cache_timeout=0
        )),

        name='schema-swagger-ui'

    ),


      # ==========================
    # API DOCUMENTATION
    # ==========================

    path(
        'api/schema/',
        SpectacularAPIView.as_view(),
        name='schema'
    ),

    path(
        'api/schema/swagger-ui/',
        docs_view(SpectacularSwaggerView.as_view(
            url_name='schema'
        )),
        name='swagger-ui'
    ),

    path(
        'api/schema/redoc/',
        docs_view(SpectacularRedocView.as_view(
            url_name='schema'
        )),
        name='redoc'
    ),

path(
    "schema/",
    SpectacularAPIView.as_view(),
    name="schema"
),

path(
    "docs/",
    docs_view(SpectacularSwaggerView.as_view(url_name="schema")),
    name="swagger-ui"
),

path(
    "redoc/",
    docs_view(SpectacularRedocView.as_view(url_name="schema")),
    name="redoc"
),

    # =====================================
    # ROUTER URLS
    # =====================================

    path(
        '',
        include(router.urls)
    ),



]