"""OpenCorporates API v0.4 : recherche de dirigeants (officers) dans les registres du monde entier.

Doc : https://api.opencorporates.com/documentation/API-Reference — GET /v0.4/officers/search
Auth : paramètre `api_token` (LEON_OPENCORPORATES_API_TOKEN). Comptes gratuits réservés aux
projets open data (partage à l'identique ODbL), sinon offre payante.
"""

from __future__ import annotations

from typing import Any

from leon.connectors._registry_common import (
    clean,
    hint_flags,
    json_or_error,
    last_name_matches,
    parse_date,
    raise_for_status,
    sort_by_hints,
    tokens,
)
from leon.connectors.base import Connector, ConnectorSkipped, register
from leon.models import Category, Finding, PersonQuery, SourceRef

API_URL = "https://api.opencorporates.com/v0.4/officers/search"
LICENSE = "ODbL (Open Database License) — attribution OpenCorporates"
MAX_PER_PAGE = 100


def _name_matches(query: PersonQuery, name: Any) -> bool:
    """Les registres écrivent « DUPONT, Jean » ou « Jean DUPONT » : on compare les mots."""
    if not last_name_matches(query, name):
        return False
    wanted = tokens(query.first_name)
    return not wanted or wanted[0] in tokens(name)


@register
class OpenCorporatesConnector(Connector):
    id = "opencorporates"
    name = "OpenCorporates"
    description = "Mandats de dirigeant dans les registres du commerce du monde entier."
    required_settings = ("opencorporates_api_token",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_OPENCORPORATES_API_TOKEN non configuré")
        limit = max(0, self.settings.max_results_per_connector)
        if limit == 0:
            return []
        params: dict[str, Any] = {
            "q": query.full_name,
            "api_token": self.settings.opencorporates_api_token,
            "per_page": min(MAX_PER_PAGE, max(limit, 10)),
            "order": "score",
        }
        resp = await self.client.get(
            API_URL,
            params=params,
            headers={"User-Agent": self.settings.user_agent, "Accept": "application/json"},
            timeout=self.settings.http_timeout,
        )
        raise_for_status(resp, self.name)
        data = json_or_error(resp, self.name)
        results = data.get("results") if isinstance(data, dict) else None
        officers = (results or {}).get("officers") or []

        findings: list[Finding] = []
        for item in officers:
            officer = item.get("officer") if isinstance(item, dict) else None
            if not isinstance(officer, dict):
                continue
            finding = self._parse(officer, query)
            if finding is not None:
                findings.append(finding)
        return sort_by_hints(findings)[:limit]

    def _parse(self, officer: dict[str, Any], query: PersonQuery) -> Finding | None:
        name = clean(officer.get("name"))
        if not name or not _name_matches(query, name):
            return None
        company = officer.get("company") or {}
        company_name = clean(company.get("name")) or "Entreprise inconnue"
        jurisdiction = clean(company.get("jurisdiction_code"))
        role = clean(officer.get("position")) or "officer"
        start = clean(officer.get("start_date"))
        end = clean(officer.get("end_date"))
        inactive = officer.get("inactive")
        address = clean(officer.get("address"))
        url = clean(officer.get("opencorporates_url")) or clean(company.get("opencorporates_url"))

        summary_parts = [
            f"{name} — {role}",
            f"juridiction : {jurisdiction}" if jurisdiction else None,
            f"n° {company.get('company_number')}" if company.get("company_number") else None,
            f"depuis le {start}" if start else None,
            f"jusqu'au {end}" if end else None,
            "mandat inactif" if inactive is True else None,
        ]
        attributes: dict[str, Any] = {
            "company_name": company_name,
            "company_number": clean(company.get("company_number")),
            "jurisdiction": jurisdiction,
            "role": role,
            "person_name": name,
            "mandate_start": start,
            "mandate_end": end,
            "inactive": inactive if isinstance(inactive, bool) else None,
            "occupation": clean(officer.get("occupation")),
            "nationality": clean(officer.get("nationality")),
            "address": address,
            "company_url": clean(company.get("opencorporates_url")),
            "country": jurisdiction.split("_")[0].upper() if jurisdiction else None,
        }
        attributes.update(hint_flags(query, company=company_name, city=address))
        return Finding(
            category=Category.COMPANY,
            title=f"{role} — {company_name}" + (f" ({jurisdiction})" if jurisdiction else ""),
            summary=" · ".join(p for p in summary_parts if p),
            url=url,
            published_at=parse_date(start),
            source=SourceRef(connector=self.id, name=self.name, url=url, license=LICENSE),
            attributes=attributes,
        )
