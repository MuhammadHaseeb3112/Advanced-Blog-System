from django.contrib import admin
from django.templatetags.static import static as static_url
from django.urls import include, path, re_path
from django.shortcuts import redirect
from django.views.static import serve


def cached_media(request, path, document_root=None):
    """Serve an uploaded file and let browsers cache it for a day."""
    response = serve(request, path, document_root=document_root)
    response['Cache-Control'] = 'public, max-age=86400'
    return response

from django.conf import settings
from django.conf.urls.static import static

from .health import health
from .seo import robots_txt, sitemap_xml
from .views import home


urlpatterns = [

    path('health/', health, name='health'),

    path('robots.txt', robots_txt, name='robots_txt'),

    path('sitemap.xml', sitemap_xml, name='sitemap'),

    path(
        'favicon.ico',
        lambda request: redirect(static_url('images/favicon.ico'), permanent=True)
    ),

    path(
        'admin/',
        admin.site.urls
    ),

    path(
        '',
        home,
        name='home'
    ),

    path(
        'accounts/',
        include('accounts.urls')
    ),

    path(
        'accounts/',
        include('allauth.urls')
    ),

    path(
        'api/',
        include('api.urls')
    ),

    path(
        '',
        include('blog.urls')
    ),

]

# Uploaded files. static() only works with DEBUG on, so production (with
# SERVE_MEDIA=True, for a single-server deploy) serves them explicitly.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif settings.SERVE_MEDIA:
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', cached_media, {'document_root': settings.MEDIA_ROOT}),
    ]
