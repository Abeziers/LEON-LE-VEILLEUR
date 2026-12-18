"""GNews API v4 — recherche d'articles de presse (https://docs.gnews.io/).

Endpoint : GET https://gnews.io/api/v4/search (``q``, ``lang``, ``max``, ``sortby``, ``apikey``).
Deux requêtes : français puis anglais. Le plan gratuit plafonne ``max`` à 10.
"""

from __future__ import annotations

from leon.connectors._webutils import (
    clean_text,
    default_headers,
    json_or_error,
    parse_date,
    quoted_name,
    safe_url,
)
from leon.connectors.base import Connector, ConnectorSkipped, register
from leon.models import Category, Finding, PersonQuery, SourceRef

GNEWS_ENDPOINT = "https://gnews.io/api/v4/search"
GNEWS_LANGS = ("fr", "en")
GNEWS_MAX_PER_CALL = 10  # limite du plan gratuit (les plans payants vont jusqu'à 100)


@register
class GNewsConnector(Connector):
    id = "gnews"
    name = "GNews"
    description = "Articles de presse (français et anglais) via l'API GNews v4."
    required_settings = ("gnews_api_key",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_GNEWS_API_KEY non configurée")
        limit = self.settings.max_results_per_connector
        findings: list[Finding] = []
        seen: set[str] = set()
        for lang in GNEWS_LANGS:
            if len(findings) >= limit:
                break
            params: dict[str, str | int] = {
                "q": quoted_name(query),
                "lang": lang,
                "max": min(GNEWS_MAX_PER_CALL, limit - len(findings)),
                "sortby": "relevance",
                "apikey": self.settings.gnews_api_key or "",
            }
            resp = await self.client.get(
                GNEWS_ENDPOINT, params=params, headers=default_headers(self.settings)
            )
            data = json_or_error(resp, "GNews") or {}
            for art in data.get("articles") or []:
                if not isinstance(art, dict):
                    continue
                url = safe_url(art.get("url"))
                if not url or url in seen:
                    continue
                seen.add(url)
                src = art.get("source") or {}
                outlet = clean_text(src.get("name"))
                findings.append(
                    Finding(
                        category=Category.NEWS,
                        title=clean_text(art.get("title")) or url,
                        summary=clean_text(art.get("description")),
                        url=url,
                        published_at=parse_date(art.get("publishedAt")),
                        source=SourceRef(
                            connector=self.id,
                            name=f"{self.name} — {outlet}" if outlet else self.name,
                            url=url,
                            license=f"© {outlet}" if outlet else None,
                        ),
                        attributes={
                            "outlet": outlet,
                            "outlet_url": safe_url(src.get("url")),
                            "lang": art.get("lang") or lang,
                            "country": src.get("country"),
                        },
                    )
                )
                if len(findings) >= limit:
                    break
        return findings
