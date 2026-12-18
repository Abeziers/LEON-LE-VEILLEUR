"""Pappers API v2 : recherche de dirigeants (mandats dans les entreprises françaises).

Doc : https://www.pappers.fr/api/documentation — GET https://api.pappers.fr/v2/recherche-dirigeants
Auth : paramètre `api_token` (LEON_PAPPERS_API_KEY). La recherche de dirigeants est annoncée
à 0 jeton par Pappers ; un compte API (100 jetons offerts) est nécessaire.
"""

from __future__ import annotations

from typing import Any

from leon.connectors._registry_common import (
    clean,
    hint_flags,
    join,
    json_or_error,
    person_matches,
    raise_for_status,
    sort_by_hints,
)
from leon.connectors.base import Connector, ConnectorSkipped, register
from leon.models import Category, Finding, PersonQuery, SourceRef

API_URL = "https://api.pappers.fr/v2/recherche-dirigeants"
PAGE_URL = "https://www.pappers.fr/entreprise/{siren}"
LICENSE = "Pappers (CGU API) — données RNE/INSEE/BODACC sous Licence Ouverte 2.0"
MAX_PER_PAGE = 100


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


@register
class PappersConnector(Connector):
    id = "pappers"
    name = "Pappers"
    description = "Mandats de dirigeant (entreprises françaises) via l'API Pappers v2."
    required_settings = ("pappers_api_key",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_PAPPERS_API_KEY non configurée")
        limit = max(0, self.settings.max_results_per_connector)
        if limit == 0:
            return []
        params: dict[str, Any] = {
            "api_token": self.settings.pappers_api_key,
            "q": query.full_name,
            "par_page": min(MAX_PER_PAGE, max(limit, 10)),
            "page": 1,
        }
        resp = await self.client.get(
            API_URL,
            params=params,
            headers={"User-Agent": self.settings.user_agent, "Accept": "application/json"},
            timeout=self.settings.http_timeout,
        )
        if resp.status_code == 404:
            return []
        raise_for_status(resp, self.name)
        data = json_or_error(resp, self.name)
        results = data.get("resultats") if isinstance(data, dict) else None

        findings: list[Finding] = []
        seen: set[tuple[str, str]] = set()
        for person in results or []:
            if not isinstance(person, dict):
                continue
            first = person.get("prenom_usuel") or person.get("prenom")
            if not person_matches(query, join(person.get("prenom"), first), person.get("nom")):
                continue
            companies = _as_list(person.get("entreprises"))
            if not companies and person.get("siren"):
                # Variante : le résultat est directement un couple (dirigeant, entreprise)
                companies = [person]
            for company in companies:
                if not isinstance(company, dict):
                    continue
                finding = self._make_finding(person, company, query)
                if finding is None:
                    continue
                key = (str(finding.attributes.get("siren")), str(finding.attributes.get("role")))
                if key in seen:
                    continue
                seen.add(key)
                findings.append(finding)
        return sort_by_hints(findings)[:limit]

    def _make_finding(
        self, person: dict[str, Any], company: dict[str, Any], query: PersonQuery
    ) -> Finding | None:
        siren = clean(company.get("siren"))
        if not siren:
            return None
        company_name = (
            clean(company.get("nom_entreprise"))
            or clean(company.get("denomination"))
            or f"SIREN {siren}"
        )
        qualites = [q for q in (clean(x) for x in _as_list(company.get("qualites"))) if q]
        role = (
            clean(company.get("qualite"))
            or (", ".join(qualites) if qualites else None)
            or clean(person.get("qualite"))
            or "dirigeant"
        )
        siege = company.get("siege") if isinstance(company.get("siege"), dict) else {}
        city = clean(siege.get("ville"))
        postal_code = clean(siege.get("code_postal"))
        address = join(siege.get("adresse_ligne_1"), postal_code, city)
        naf = clean(company.get("code_naf"))
        naf_label = clean(company.get("libelle_code_naf"))
        created = clean(company.get("date_creation"))
        ceased = company.get("entreprise_cessee")
        status = None if ceased is None else ("cessée" if ceased else "active")
        current = company.get("actuel")
        person_name = join(person.get("prenom_usuel") or person.get("prenom"), person.get("nom"))
        url = PAGE_URL.format(siren=siren)

        summary_parts = [
            f"{person_name} — {role}" if person_name else role,
            f"NAF {naf} ({naf_label})" if naf and naf_label else (f"NAF {naf}" if naf else None),
            f"siège : {address}" if address else None,
            f"créée le {created}" if created else None,
            f"état : {status}" if status else None,
            "mandat terminé" if current is False else None,
        ]
        attributes: dict[str, Any] = {
            "siren": siren,
            "company_name": company_name,
            "role": role,
            "naf": naf,
            "naf_label": naf_label,
            "legal_form": clean(company.get("forme_juridique")),
            "address": address,
            "city": city,
            "postal_code": postal_code,
            "creation_date": created,
            "status": status,
            "current_mandate": current if isinstance(current, bool) else None,
            "mandate_start": clean(company.get("date_prise_de_poste")),
            "mandate_end": clean(company.get("date_depart_de_poste")),
            "person_name": person_name,
            "birth_date": clean(person.get("date_de_naissance_formate"))
            or clean(person.get("date_de_naissance")),
            "nationality": clean(person.get("nationalite")),
            "country": "FR",
        }
        attributes.update(hint_flags(query, company=company_name, city=city))
        return Finding(
            category=Category.COMPANY,
            title=f"{role} — {company_name}",
            summary=" · ".join(p for p in summary_parts if p),
            url=url,
            source=SourceRef(connector=self.id, name=self.name, url=url, license=LICENSE),
            attributes=attributes,
        )
