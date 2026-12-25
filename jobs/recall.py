"""Postgres candidate retrieval. Exact alias validation still runs per posting."""

from django.contrib.postgres.search import SearchQuery, SearchVector
from django.db.models import Q, QuerySet

from .contracts import ROLES, SearchSpec
from .models import Posting


def recall(query: QuerySet[Posting], spec: SearchSpec) -> QuerySet[Posting]:
    mask = Q()
    for role in spec.must.role_any:
        for term in ROLES.get(role, (role,)):
            mask |= Q(title__icontains=term)
            if term.isascii() and len(term) > 2:
                mask |= Q(document=SearchQuery(term, config="simple"))
    return query.alias(document=SearchVector("title", config="simple")).filter(mask)
