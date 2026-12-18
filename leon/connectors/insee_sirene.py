"""INSEE API Sirene 3.11 : entrepreneurs individuels (unités légales personnes physiques).

Portail : https://portail-api.insee.fr — base https://api.insee.fr/api-sirene/3.11
Auth : en-tête `X-INSEE-Api-Key-Integration` (LEON_INSEE_API_KEY). Limite : 30 requêtes/min.
La v3.11 est maintenue en parallèle de la v4 (https://api.insee.fr/api-sirene/4) jusqu'à mi-2028.

On interroge /siret (établissements sièges) avec une requête multicritère sur les variables
courantes de l'unité légale, ce qui fournit aussi la commune du siège.
Les unités en diffusion partielle (statutDiffusionUniteLegale = "P") sont ignorées : leur
identité n'est pas diffusable.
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

API_URL = "https://api.insee.fr/api-sirene/3.11/siret"
PAGE_URL = "https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}"
LICENSE = "Licence Ouverte 2.0"
MAX_NOMBRE = 1000

_ETAT = {"A": "active", "C": "cessée", "F": "fermé"}


def _quote(value: str) -> str:
    """Valeur entre guillemets pour la syntaxe multicritère Sirene (majuscules, sans guillemets)."""
    cleaned = value.replace('"', " ").replace("\\", " ").strip().upper()
    return f'"{" ".join(cleaned.split())}"'


def build_query(query: PersonQuery) -> str:
    first = query.first_name.split()[0] if query.first_name.split() else query.first_name
    return (
        f"nomUniteLegale:{_quote(query.last_name)}"
        f" AND prenom1UniteLegale:{_quote(first)}"
        " AND etablissementSiege:true"
    )


@register
class InseeSireneConnector(Connector):
    id = "insee_sirene"
    name = "INSEE — API Sirene"
    description = (
        "Entrepreneurs individuels (micro-entreprises, professions libérales...) inscrits au "
        "répertoire Sirene de l'INSEE."
    )
    required_settings = ("insee_api_key",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise ConnectorSkipped("LEON_INSEE_API_KEY non configurée")
        limit = max(0, self.settings.max_results_per_connector)
        if limit == 0:
            return []
        params = {"q": build_query(query), "nombre": min(MAX_NOMBRE, limit)}
        resp = await self.client.get(
            API_URL,
            params=params,
            headers={
                "X-INSEE-Api-Key-Integration": str(self.settings.insee_api_key),
                "User-Agent": self.settings.user_agent,
                "Accept": "application/json",
            },
            timeout=self.settings.http_timeout,
        )
        if resp.status_code == 404:  # "Aucun élément trouvé"
            return []
        raise_for_status(resp, self.name)
        data = json_or_error(resp, self.name)
        etablissements = data.get("etablissements") if isinstance(data, dict) else None

        findings: list[Finding] = []
        seen: set[str] = set()
        for etab in etablissements or []:
            finding = self._parse(etab, query) if isinstance(etab, dict) else None
            if finding is None:
                continue
            siren = str(finding.attributes["siren"])
            if siren in seen:
                continue
            seen.add(siren)
            findings.append(finding)
        return sort_by_hints(findings)[:limit]

    def _parse(self, etab: dict[str, Any], query: PersonQuery) -> Finding | None:
        ul = etab.get("uniteLegale") or {}
        siren = clean(etab.get("siren"))
        if not siren or ul.get("statutDiffusionUniteLegale") == "P":
            return None
        last = clean(ul.get("nomUsageUniteLegale")) or clean(ul.get("nomUniteLegale"))
        firsts = join(
            ul.get("prenom1UniteLegale"),
            ul.get("prenom2UniteLegale"),
            ul.get("prenom3UniteLegale"),
            ul.get("prenom4UniteLegale"),
            ul.get("prenomUsuelUniteLegale"),
        )
        birth_last = clean(ul.get("nomUniteLegale"))
        if not (person_matches(query, firsts, last) or person_matches(query, firsts, birth_last)):
            return None

        periods = etab.get("periodesEtablissement") or [{}]
        current_period = periods[0] if isinstance(periods[0], dict) else {}
        trade_name = clean(current_period.get("denominationUsuelleEtablissement")) or clean(
            current_period.get("enseigne1Etablissement")
        )
        person_name = join(ul.get("prenomUsuelUniteLegale") or ul.get("prenom1UniteLegale"), last)
        pseudonym = clean(ul.get("pseudonymeUniteLegale"))
        company_name = trade_name or person_name or f"SIREN {siren}"

        adr = etab.get("adresseEtablissement") or {}
        city = clean(adr.get("libelleCommuneEtablissement"))
        postal_code = clean(adr.get("codePostalEtablissement"))
        address = join(
            adr.get("numeroVoieEtablissement"),
            adr.get("typeVoieEtablissement"),
            adr.get("libelleVoieEtablissement"),
            postal_code,
            city,
        )
        naf = clean(ul.get("activitePrincipaleUniteLegale"))
        created = clean(ul.get("dateCreationUniteLegale"))
        etat = clean(ul.get("etatAdministratifUniteLegale"))
        status = _ETAT.get(etat or "", etat)
        url = PAGE_URL.format(siren=siren)
        role = "Entrepreneur individuel"

        summary_parts = [
            f"{person_name} — {role}" if person_name else role,
            f"nom commercial : {trade_name}" if trade_name else None,
            f"activité NAF {naf}" if naf else None,
            f"siège : {address}" if address else None,
            f"créée le {created}" if created else None,
            f"état : {status}" if status else None,
        ]
        attributes: dict[str, Any] = {
            "siren": siren,
            "siret": clean(etab.get("siret")),
            "company_name": company_name,
            "role": role,
            "naf": naf,
            "legal_form_code": clean(ul.get("categorieJuridiqueUniteLegale")),
            "address": address,
            "city": city,
            "postal_code": postal_code,
            "creation_date": created,
            "status": status,
            "person_name": person_name,
            "pseudonym": pseudonym,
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
