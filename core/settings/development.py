from .base import *  # noqa: F401,F403

DEBUG = True

ALLOWED_HOSTS = ['*']


# For development
CORS_ALLOW_ALL_ORIGINS = True


# =========================
# DJANGO DEBUG TOOLBAR (development only)
# =========================
# Installed from requirements-dev.txt; never in production or tests.
# Shows SQL queries per page to spot N+1 problems.
try:
    import debug_toolbar  # noqa: F401
except ImportError:
    pass
else:
    INSTALLED_APPS += ['debug_toolbar']  # noqa: F405
    MIDDLEWARE.insert(  # noqa: F405
        MIDDLEWARE.index('django.middleware.csp.ContentSecurityPolicyMiddleware') + 1,  # noqa: F405
        'debug_toolbar.middleware.DebugToolbarMiddleware',
    )
    INTERNAL_IPS = ['127.0.0.1', '::1']
    DEBUG_TOOLBAR_CONFIG = {
        # Inside Docker the browser's IP is not 127.0.0.1.
        'SHOW_TOOLBAR_CALLBACK': lambda request: DEBUG,
        'IS_RUNNING_TESTS': False,
    }
