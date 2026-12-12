from django.conf import settings


class PermissionsPolicyMiddleware:
    """Send a Permissions-Policy header built from settings.PERMISSIONS_POLICY.

    Each feature maps to a list of allowed origins: [] blocks it everywhere,
    ["self"] allows only this site.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        policy = getattr(settings, "PERMISSIONS_POLICY", {})
        self.header = ", ".join(
            f"{feature}=({' '.join(self.origin(o) for o in origins)})"
            for feature, origins in policy.items()
        )

    @staticmethod
    def origin(value):
        return value if value in ("self", "*") else f'"{value}"'

    def __call__(self, request):
        response = self.get_response(request)
        if self.header and "Permissions-Policy" not in response:
            response["Permissions-Policy"] = self.header
        return response
