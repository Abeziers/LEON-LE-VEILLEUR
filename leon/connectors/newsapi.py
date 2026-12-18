"""NewsAPI.org — endpoint /v2/everything (https://newsapi.org/docs/endpoints/everything).

Auth : en-tête ``X-Api-Key``. ``pageSize`` ≤ 100. Le plan gratuit « Developer » est réservé au
développement (articles avec 24 h de délai, historique d'un mois).
"""

from __future__ import annotations

from leon.connectors._webutils import (
    ConnectorError,
    clean_text,
    default_headers,
    json_or_error,
    parse_date,
    quoted_name,
    safe_url,
)
from leon.connectors.base import Connector, ConnectorSkipped, register
from leon.models import Category, Finding, PersonQuery, SourceRef

NEWSAPI_ENDPOINT = "https://newsapi.org/v2/everything"


@register
class NewsAPIConnector(Connector):
    id = "newsapi"
    name = "NewsAPI.org"
    description = "Articles de presse via NewsAPI.org (/v2/everything)."
    required_settings = ("newsapi_key",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_NEWSAPI_KEY non configurée")
        limit = self.settings.max_results_per_connector
        params: dict[str, str | int] = {
            "q": quoted_name(query),
            "searchIn": "title,description,content",
            "sortBy": "relevancy",
            "pageSize": max(1, min(100, limit)),
            "page": 1,
        }
        headers = default_headers(self.settings, **{"X-Api-Key": self.settings.newsapi_key or ""})
        resp = await self.client.get(NEWSAPI_ENDPOINT, params=params, headers=headers)
        data = json_or_error(resp, "NewsAPI") or {}
        if data.get("status") == "error":
            raise ConnectorError(f"NewsAPI : {data.get('code')} — {data.get('message')}")
        findings: list[Finding] = []
        seen: set[str] = set()
        for art in data.get("articles") or []:
            if not isinstance(art, dict):
                continue
            title = clean_text(art.get("title"))
            url = safe_url(art.get("url"))
            # NewsAPI renvoie des entrées « [Removed] » pour les articles retirés
            if not url or url in seen or not title or title == "[Removed]":
                continue
            seen.add(url)
            outlet = clean_text((art.get("source") or {}).get("name"))
            findings.append(
                Finding(
                    category=Category.NEWS,
                    title=title,
                    summary=clean_text(art.get("description")),
                    url=url,
                    published_at=parse_date(art.get("publishedAt")),
                    source=SourceRef(
                        connector=self.id,
                        name=f"{self.name} — {outlet}" if outlet else self.name,
                        url=url,
                        license=f"© {outlet}" if outlet else None,
                    ),
                    attributes={"outlet": outlet, "author": clean_text(art.get("author"))},
                )
            )
            if len(findings) >= limit:
                break
        return findings
