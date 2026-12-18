"""Google News — flux RSS public de recherche (sans clé).

URL : https://news.google.com/rss/search?q=...&hl=fr&gl=FR&ceid=FR:fr
Le texte est récupéré via httpx puis analysé avec feedparser (aucun accès aux articles eux-mêmes).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import feedparser

from leon.connectors._webutils import (
    ConnectorError,
    check_response,
    clean_text,
    default_headers,
    parse_date,
    quoted_name,
    safe_url,
)
from leon.connectors.base import Connector, register
from leon.models import Category, Finding, PersonQuery, SourceRef

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"


def _entry_date(entry: Any) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        try:
            return datetime(*parsed[:6], tzinfo=UTC)
        except (TypeError, ValueError):
            pass
    return parse_date(entry.get("published"))


@register
class GoogleNewsRSSConnector(Connector):
    id = "google_news_rss"
    name = "Google News (RSS)"
    description = "Articles de presse via le flux RSS public de recherche Google News (fr)."
    required_settings = ()

    async def search(self, query: PersonQuery) -> list[Finding]:
        country = (query.country or "FR").upper()
        params = {
            "q": quoted_name(query),
            "hl": "fr",
            "gl": country,
            "ceid": f"{country}:fr",
        }
        headers = default_headers(
            self.settings, Accept="application/rss+xml, application/xml;q=0.9, */*;q=0.5"
        )
        resp = await self.client.get(GOOGLE_NEWS_RSS, params=params, headers=headers)
        check_response(resp, "Google News RSS")
        feed = feedparser.parse(resp.text)
        if feed.get("bozo") and not feed.get("entries"):
            raise ConnectorError("Google News RSS : flux illisible")
        limit = self.settings.max_results_per_connector
        findings: list[Finding] = []
        seen: set[str] = set()
        for entry in feed.get("entries") or []:
            url = safe_url(entry.get("link"))
            if not url or url in seen:
                continue
            seen.add(url)
            src = entry.get("source") or {}
            outlet = clean_text(src.get("title"))
            title = clean_text(entry.get("title")) or url
            # Les titres Google News se terminent par « - Nom du média »
            if outlet and title.endswith(f" - {outlet}"):
                title = title[: -len(f" - {outlet}")].strip()
            summary = clean_text(entry.get("summary"))
            if summary and summary.startswith(title):
                summary = None  # la description ne fait que répéter le titre + le média
            findings.append(
                Finding(
                    category=Category.NEWS,
                    title=title,
                    summary=summary,
                    url=url,
                    published_at=_entry_date(entry),
                    source=SourceRef(
                        connector=self.id,
                        name=f"{self.name} — {outlet}" if outlet else self.name,
                        url=url,
                        license=f"© {outlet}" if outlet else None,
                    ),
                    attributes={"outlet": outlet, "outlet_url": safe_url(src.get("href"))},
                )
            )
            if len(findings) >= limit:
                break
        return findings
