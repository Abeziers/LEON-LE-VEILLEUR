"""Google Programmable Search — Custom Search JSON API.

Endpoint : GET https://www.googleapis.com/customsearch/v1 (``key``, ``cx``, ``q``, ``num`` ≤ 10,
``start`` 1..91). ATTENTION : API fermée aux nouveaux clients et dont l'arrêt est annoncé
pour le 1er janvier 2027 (cf. developers.google.com/custom-search/v1/overview).
"""

from __future__ import annotations

from typing import Any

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
from leon.connectors.brave import SearchHit
from leon.models import Category, Finding, PersonQuery, SourceRef

GOOGLE_CSE_ENDPOINT = "https://www.googleapis.com/customsearch/v1"
GOOGLE_CSE_MAX_NUM = 10
GOOGLE_CSE_MAX_START = 91

_DATE_META_KEYS = (
    "article:published_time",
    "og:article:published_time",
    "datepublished",
    "date",
    "dc.date",
    "article:modified_time",
)


def _published(item: dict[str, Any]) -> Any:
    pagemap = item.get("pagemap") or {}
    for tags in pagemap.get("metatags") or []:
        if not isinstance(tags, dict):
            continue
        for key in _DATE_META_KEYS:
            dt = parse_date(tags.get(key))
            if dt:
                return dt
    return None


async def google_cse_search(
    client: httpx.AsyncClient,
    settings: Settings,
    q: str,
    *,
    limit: int,
    country: str | None = "FR",
    language: str | None = "fr",
) -> list[SearchHit]:
    """Interroge Google Custom Search et renvoie jusqu'à ``limit`` résultats normalisés."""
    if not (settings.google_cse_api_key and settings.google_cse_cx):
        raise ConnectorSkipped("LEON_GOOGLE_CSE_API_KEY / LEON_GOOGLE_CSE_CX non configurées")
    headers = default_headers(settings)
    hits: list[SearchHit] = []
    seen: set[str] = set()
    start = 1
    while len(hits) < limit and start <= GOOGLE_CSE_MAX_START:
        params: dict[str, str | int] = {
            "key": settings.google_cse_api_key,
            "cx": settings.google_cse_cx,
            "q": q,
            "num": min(GOOGLE_CSE_MAX_NUM, max(1, limit - len(hits))),
            "start": start,
            "safe": "active",
        }
        if country:
            params["gl"] = country.lower()
        if language:
            params["hl"] = language
        resp = await client.get(GOOGLE_CSE_ENDPOINT, params=params, headers=headers)
        data = json_or_error(resp, "Google Custom Search") or {}
        items = data.get("items") or []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = safe_url(item.get("link"))
            if not url or url in seen:
                continue
            seen.add(url)
            hits.append(
                SearchHit(
                    title=clean_text(item.get("title")) or url,
                    url=url,
                    snippet=clean_text(item.get("snippet")),
                    published_at=_published(item),
                    site_name=item.get("displayLink"),
                )
            )
            if len(hits) >= limit:
                break
        next_pages = (data.get("queries") or {}).get("nextPage") or []
        if not items or not next_pages:
            break
        start = int(next_pages[0].get("startIndex") or start + GOOGLE_CSE_MAX_NUM)
    return hits


@register
class GoogleCSEConnector(Connector):
    id = "google_cse"
    name = "Google Programmable Search"
    description = (
        "Recherche web via l'API Google Custom Search JSON "
        "(fermée aux nouveaux clients, arrêt annoncé au 01/01/2027)."
    )
    required_settings = ("google_cse_api_key", "google_cse_cx")

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_GOOGLE_CSE_API_KEY / LEON_GOOGLE_CSE_CX non configurées")
        hits = await google_cse_search(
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
