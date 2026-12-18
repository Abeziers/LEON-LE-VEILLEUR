"""API Recherche d'entreprises (DINUM / data.gouv.fr) : mandats de dirigeant, sans clé.

Doc : https://recherche-entreprises.api.gouv.fr/docs/ — GET /search
Paramètres utilisés : nom_personne, prenoms_personne, type_personne=dirigeant,
per_page (max 25), page.
Limite : 7 requêtes/s par IP.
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
from leon.connectors.base import Connector, register
from leon.models import Category, Finding, PersonQuery, SourceRef

API_URL = "https://recherche-entreprises.api.gouv.fr/search"
PAGE_URL = "https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}"
LICENSE = "Licence Ouverte 2.0"
MAX_PER_PAGE = 25
MAX_PAGES = 4

_ETAT = {"A": "active", "C": "cessée"}


@register
class RechercheEntreprisesConnector(Connector):
    id = "recherche_entreprises"
    name = "Annuaire des Entreprises (API Recherche d'entreprises)"
    description = (
        "Mandats de dirigeant dans les entreprises françaises (API publique de l'État, "
        "données RNE/Sirene, sans clé)."
    )
    required_settings = ()

    async def search(self, query: PersonQuery) -> list[Finding]:
        limit = max(0, self.settings.max_results_per_connector)
        if limit == 0:
            return []
        findings: list[Finding] = []
        page = 1
        while len(findings) < limit and page <= MAX_PAGES:
            data = await self._fetch(query, page, min(MAX_PER_PAGE, limit))
            results = data.get("results") or []
            for company in results:
                findings.extend(self._parse_company(company, query))
            total_pages = int(data.get("total_pages") or 1)
            if not results or page >= total_pages:
                break
            page += 1
        return sort_by_hints(findings)[:limit]

    async def _fetch(self, query: PersonQuery, page: int, per_page: int) -> dict[str, Any]:
        params: dict[str, Any] = {
            "nom_personne": query.last_name.strip(),
            "prenoms_personne": query.first_name.strip(),
            "type_personne": "dirigeant",
            "per_page": per_page,
            "page": page,
        }
        resp = await self.client.get(
            API_URL,
            params=params,
            headers={"User-Agent": self.settings.user_agent, "Accept": "application/json"},
            timeout=self.settings.http_timeout,
        )
        raise_for_status(resp, self.name)
        data = json_or_error(resp, self.name)
        return data if isinstance(data, dict) else {}

    def _parse_company(self, company: dict[str, Any], query: PersonQuery) -> list[Finding]:
        siren = clean(company.get("siren"))
        if not siren:
            return []
        company_name = (
            clean(company.get("nom_complet"))
            or clean(company.get("nom_raison_sociale"))
            or f"SIREN {siren}"
        )
        siege = company.get("siege") or {}
        city = clean(siege.get("libelle_commune"))
        address = clean(siege.get("adresse"))
        naf = clean(company.get("activite_principale")) or clean(siege.get("activite_principale"))
        created = clean(company.get("date_creation"))
        etat = clean(company.get("etat_administratif"))
        status = _ETAT.get(etat or "", etat)
        url = PAGE_URL.format(siren=siren)

        out: list[Finding] = []
        for dirigeant in company.get("dirigeants") or []:
            if dirigeant.get("type_dirigeant") not in (None, "personne physique"):
                continue
            if not person_matches(query, dirigeant.get("prenoms"), dirigeant.get("nom")):
                continue
            role = clean(dirigeant.get("qualite")) or "dirigeant"
            person = join(dirigeant.get("prenoms"), dirigeant.get("nom"))
            birth_year = dirigeant.get("annee_de_naissance")
            summary_parts = [
                f"{person} — {role}" if person else role,
                f"activité NAF {naf}" if naf else None,
                f"siège : {address}" if address else None,
                f"créée le {created}" if created else None,
                f"état : {status}" if status else None,
            ]
            attributes: dict[str, Any] = {
                "siren": siren,
                "company_name": company_name,
                "role": role,
                "naf": naf,
                "address": address,
                "city": city,
                "postal_code": clean(siege.get("code_postal")),
                "creation_date": created,
                "status": status,
                "legal_form_code": clean(company.get("nature_juridique")),
                "person_name": person,
                "birth_year": str(birth_year) if birth_year else None,
                "country": "FR",
            }
            attributes.update(hint_flags(query, company=company_name, city=city))
            out.append(
                Finding(
                    category=Category.COMPANY,
                    title=f"{role} — {company_name}",
                    summary=" · ".join(p for p in summary_parts if p),
                    url=url,
                    source=SourceRef(connector=self.id, name=self.name, url=url, license=LICENSE),
                    attributes=attributes,
                )
            )
        return out
