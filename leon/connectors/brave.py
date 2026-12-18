"""Brave Search API — recherche web (https://api-dashboard.search.brave.com/).

Endpoint : GET https://api.search.brave.com/res/v1/web/search
Auth     : en-tête ``X-Subscription-Token``. ``count`` ≤ 20, ``offset`` = index de page (0..9).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import httpx

from leon.config import Settings
from leon.connectors._webutils import (
    build_query,
    clean_text,
    default_headers,
    json_or_error,
    parse_date,
    safe_url,
)
from leon.connectors.base import Connector, ConnectorSkipped, register
from leon.models import Category, Finding, PersonQuery, SourceRef

BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
BRAVE_MAX_COUNT = 20
BRAVE_MAX_OFFSET = 9


@dataclass(slots=True)
class SearchHit:
    """Résultat normalisé d'un moteur de recherche (réutilisé par social_profiles)."""

    title: str
    url: str
    snippet: str | None = None
    published_at: datetime | None = None
    site_name: str | None = None


async def brave_search(
    client: httpx.AsyncClient,
    settings: Settings,
    q: str,
    *,
    limit: int,
    country: str | None = "FR",
    search_lang: str | None = "fr",
) -> list[SearchHit]:
    """Interroge Brave Web Search et renvoie jusqu'à ``limit`` résultats normalisés."""
    if not settings.brave_api_key:
        raise ConnectorSkipped("LEON_BRAVE_API_KEY non configurée")
    headers = default_headers(settings, **{"X-Subscription-Token": settings.brave_api_key})
    hits: list[SearchHit] = []
    seen: set[str] = set()
    offset = 0
    while len(hits) < limit and offset <= BRAVE_MAX_OFFSET:
        params: dict[str, str | int] = {
            "q": q,
            "count": min(BRAVE_MAX_COUNT, max(1, limit)),
            "offset": offset,
            "safesearch": "moderate",
        }
        if country:
            params["country"] = country.upper()
        if search_lang:
            params["search_lang"] = search_lang
        resp = await client.get(BRAVE_ENDPOINT, params=params, headers=headers)
        data = json_or_error(resp, "Brave Search")
        web = (data or {}).get("web") or {}
        results = web.get("results") or []
        for item in results:
            if not isinstance(item, dict):
                continue
            url = safe_url(item.get("url"))
            if not url or url in seen:
                continue
            seen.add(url)
            profile = item.get("profile") or {}
            meta = item.get("meta_url") or {}
            hits.append(
                SearchHit(
                    title=clean_text(item.get("title")) or url,
                    url=url,
                    snippet=clean_text(item.get("description")),
                    published_at=parse_date(item.get("page_age")),
                    site_name=clean_text(profile.get("name")) or meta.get("hostname"),
                )
            )
            if len(hits) >= limit:
                break
        more = ((data or {}).get("query") or {}).get("more_results_available")
        if not results or not more:
            break
        offset += 1
    return hits


@register
class BraveConnector(Connector):
    id = "brave"
    name = "Brave Search"
    description = "Recherche web via l'API officielle Brave Search."
    required_settings = ("brave_api_key",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_BRAVE_API_KEY non configurée")
        hits = await brave_search(
            self.client,
            self.settings,
            build_query(query),
            limit=self.settings.max_results_per_connector,
            country=query.country,
        )
        return [
            Finding(
                category=Category.WEB,
                title=h.title,
                summary=h.snippet,
                url=h.url,
                published_at=h.published_at,
                source=SourceRef(connector=self.id, name=self.name, url=h.url),
                attributes={"site": h.site_name, "rank": i + 1},
            )
            for i, h in enumerate(hits)
        ]
