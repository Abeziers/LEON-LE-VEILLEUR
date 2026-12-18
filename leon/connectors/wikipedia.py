"""Wikipedia — API MediaWiki de recherche plein texte (fr puis en), sans clé.

Endpoint : GET https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch=...
Contenu sous licence CC BY-SA 4.0.
"""

from __future__ import annotations

from urllib.parse import quote

from leon.connectors._webutils import (
    clean_text,
    default_headers,
    json_or_error,
    parse_date,
    quoted_name,
)
from leon.connectors.base import Connector, register
from leon.models import Category, Finding, PersonQuery, SourceRef

WIKIPEDIA_LANGS = ("fr", "en")


def wikipedia_api(lang: str) -> str:
    return f"https://{lang}.wikipedia.org/w/api.php"


def wikipedia_page_url(lang: str, title: str) -> str:
    return f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'), safe='_()')}"


@register
class WikipediaConnector(Connector):
    id = "wikipedia"
    name = "Wikipedia"
    description = "Articles Wikipédia (français puis anglais) mentionnant la personne."
    required_settings = ()

    async def search(self, query: PersonQuery) -> list[Finding]:
        limit = self.settings.max_results_per_connector
        findings: list[Finding] = []
        seen_titles: set[tuple[str, str]] = set()
        for lang in WIKIPEDIA_LANGS:
            if len(findings) >= limit:
                break
            params: dict[str, str | int] = {
                "action": "query",
                "list": "search",
                "srsearch": quoted_name(query),
                "srlimit": max(1, min(50, limit - len(findings))),
                "srprop": "snippet|timestamp|wordcount",
                "format": "json",
                "formatversion": 2,
                "utf8": 1,
            }
            resp = await self.client.get(
                wikipedia_api(lang), params=params, headers=default_headers(self.settings)
            )
            data = json_or_error(resp, f"Wikipedia ({lang})") or {}
            for item in (data.get("query") or {}).get("search") or []:
                title = clean_text(item.get("title")) if isinstance(item, dict) else None
                if not title or (lang, title) in seen_titles:
                    continue
                seen_titles.add((lang, title))
                url = wikipedia_page_url(lang, title)
                modified = parse_date(item.get("timestamp"))
                findings.append(
                    Finding(
                        category=Category.ENCYCLOPEDIA,
                        title=f"{title} — Wikipédia ({lang})",
                        summary=clean_text(item.get("snippet")),
                        url=url,
                        source=SourceRef(
                            connector=self.id,
                            name=f"Wikipédia ({lang})",
                            url=url,
                            license="CC BY-SA 4.0",
                        ),
                        attributes={
                            "lang": lang,
                            "page_title": title,
                            "pageid": item.get("pageid"),
                            "wordcount": item.get("wordcount"),
                            "last_modified": modified.isoformat() if modified else None,
                        },
                    )
                )
                if len(findings) >= limit:
                    break
        return findings
