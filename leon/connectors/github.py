"""GitHub REST API — recherche d'utilisateurs puis profils publics.

Endpoints : GET https://api.github.com/search/users?q="Prénom Nom" in:name
            GET https://api.github.com/users/{login}
Jeton optionnel (LEON_GITHUB_TOKEN) : sans jeton, 10 recherches/min et 60 requêtes/h.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from leon.connectors._webutils import (
    ConnectorError,
    clean_text,
    default_headers,
    json_or_error,
    parse_date,
    safe_url,
)
from leon.connectors.base import Connector, register
from leon.models import Category, Finding, PersonQuery, SourceRef

GITHUB_API = "https://api.github.com"
GITHUB_DETAILS_MAX = 10  # profils détaillés au maximum (économie de quota)


@register
class GitHubConnector(Connector):
    id = "github"
    name = "GitHub"
    description = "Comptes GitHub publics dont le nom correspond (API REST officielle)."
    required_settings = ()  # LEON_GITHUB_TOKEN est optionnel

    def _headers(self) -> dict[str, str]:
        headers = default_headers(
            self.settings,
            Accept="application/vnd.github+json",
            **{"X-GitHub-Api-Version": "2022-11-28"},
        )
        if self.settings.github_token:
            headers["Authorization"] = f"Bearer {self.settings.github_token}"
        return headers

    async def _details(self, login: str) -> dict[str, Any] | None:
        try:
            resp = await self.client.get(f"{GITHUB_API}/users/{login}", headers=self._headers())
            data = json_or_error(resp, "GitHub")
        except (ConnectorError, httpx.HTTPError):  # un profil en échec n'arrête pas tout
            return None
        return data if isinstance(data, dict) else None

    async def search(self, query: PersonQuery) -> list[Finding]:
        limit = self.settings.max_results_per_connector
        params: dict[str, str | int] = {
            "q": f'"{query.full_name}" in:name',
            "per_page": max(1, min(100, limit)),
        }
        resp = await self.client.get(
            f"{GITHUB_API}/search/users", params=params, headers=self._headers()
        )
        data = json_or_error(resp, "GitHub") or {}
        items = [i for i in (data.get("items") or []) if isinstance(i, dict) and i.get("login")][
            :limit
        ]
        top = items[:GITHUB_DETAILS_MAX]
        details = await asyncio.gather(*(self._details(i["login"]) for i in top))
        detail_map = {i["login"]: d for i, d in zip(top, details, strict=True) if d}

        findings: list[Finding] = []
        for item in items:
            login = item["login"]
            user = {**item, **detail_map.get(login, {})}
            url = safe_url(user.get("html_url")) or f"https://github.com/{login}"
            name = clean_text(user.get("name"))
            created = parse_date(user.get("created_at"))
            findings.append(
                Finding(
                    category=Category.CODE,
                    title=f"GitHub : {name} (@{login})" if name else f"GitHub : @{login}",
                    summary=clean_text(user.get("bio")),
                    url=url,
                    source=SourceRef(connector=self.id, name=self.name, url=url),
                    attributes={
                        "network": "github",
                        "handle": login,
                        "name": name,
                        "company": clean_text(user.get("company")),
                        "location": clean_text(user.get("location")),
                        "blog": clean_text(user.get("blog")),
                        "twitter_username": clean_text(user.get("twitter_username")),
                        "public_repos": user.get("public_repos"),
                        "followers": user.get("followers"),
                        "account_type": user.get("type"),
                        "created_at": created.isoformat() if created else None,
                        "details_fetched": login in detail_map,
                    },
                )
            )
        return findings
