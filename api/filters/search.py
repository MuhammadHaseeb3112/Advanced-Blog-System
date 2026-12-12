from rest_framework.filters import BaseFilterBackend, OrderingFilter


class FullTextSearchFilter(BaseFilterBackend):
    """?search=... uses PostgreSQL full-text search (GIN index) on posts,
    best matches first (see BlogPostQuerySet.search)."""

    search_param = "search"

    def filter_queryset(self, request, queryset, view):
        text = request.query_params.get(self.search_param, "").strip()
        return queryset.search(text) if text else queryset

    def get_schema_operation_parameters(self, view):
        return [{
            "name": self.search_param,
            "required": False,
            "in": "query",
            "description": "Full-text search in title, summary and body (prefix matching).",
            "schema": {"type": "string"},
        }]


class SearchAwareOrderingFilter(OrderingFilter):
    """Like OrderingFilter, but a search without ?ordering= keeps the
    relevance order instead of the view's default ordering."""

    def filter_queryset(self, request, queryset, view):
        searching = request.query_params.get(FullTextSearchFilter.search_param, "").strip()
        if searching and not request.query_params.get(self.ordering_param):
            return queryset
        return super().filter_queryset(request, queryset, view)
