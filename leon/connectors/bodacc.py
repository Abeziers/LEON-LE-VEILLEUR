"""BODACC (Bulletin officiel des annonces civiles et commerciales) via l'API open data de la DILA.

API Explore v2.1 (Opendatasoft) : https://bodacc-datadila.opendatasoft.com/api/explore/v2.1
Jeu de données : annonces-commerciales. Sans clé. Licence Ouverte 2.0.
Recherche plein texte sur le nom complet, puis filtrage local
(nom + prénom présents dans l'annonce).
"""

from __future__ import annotations

import json
import re
from typing import Any

from leon.connectors._registry_common import (
    clean,
    contains_tokens,
    first_name_matches,
    hint_flags,
    json_or_error,
    last_name_matches,
    parse_date,
    raise_for_status,
    sort_by_hints,
    tokens,
)
from leon.connectors.base import Connector, register
from leon.models import Category, Finding, PersonQuery, SourceRef

API_URL = (
    "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
    "annonces-commerciales/records"
)
ANNONCE_URL = "https://www.bodacc.fr/pages/annonces-commerciales-detail/?q.id=id:{id}"
LICENSE = "Licence Ouverte 2.0"
MAX_LIMIT = 100

_JSON_FIELDS = (
    "listepersonnes",
    "listeetablissements",
    "jugement",
    "acte",
    "modificationsgenerales",
    "radiationaurcs",
    "depot",
    "listeprecedentexploitant",
    "listeprecedentproprietaire",
    "divers",
)
_SIREN_RE = re.compile(r"^\d{9}$")


def _maybe_json(value: Any) -> Any:
    """Dans l'API, les blocs structurés sont souvent des chaînes JSON."""
    if isinstance(value, str) and value[:1] in "{[":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _leaf_texts(value: Any) -> list[str]:
    """Toutes les chaînes « feuilles » d'un bloc (dict/list imbriqués)."""
    if value is None:
        return []
    if isinstance(value, dict):
        return [t for v in value.values() for t in _leaf_texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in _leaf_texts(v)]
    return [str(value)]


def _leaf_dicts(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value, *[d for v in value.values() for d in _leaf_dicts(v)]]
    if isinstance(value, list):
        return [d for v in value for d in _leaf_dicts(v)]
    return []


def _odsql_literal(text: str) -> str:
    cleaned = " ".join(text.replace('"', " ").replace("\\", " ").split())
    return f'"{cleaned}"'


def _siren(registre: Any) -> str | None:
    for item in registre if isinstance(registre, list) else [registre]:
        candidate = str(item or "").replace(" ", "")
        if _SIREN_RE.match(candidate):
            return candidate
    return None


def _names_close(query: PersonQuery, text: str) -> bool:
    """Prénom collé au nom (« Jean Dupont », « Jean Michel Dupont », « DUPONT Jean »)."""
    if not (last_name_matches(query, text) and first_name_matches(query, text)):
        return False
    words = tokens(text)
    last = tokens(query.last_name)
    first = tokens(query.first_name)[:1]
    if not first:
        return True
    last_pos = [i for i in range(len(words) - len(last) + 1) if words[i : i + len(last)] == last]
    first_pos = [i for i, w in enumerate(words) if w == first[0]]
    return any(i - 3 <= j <= i - 1 or j == i + len(last) for i in last_pos for j in first_pos)


@register
class BodaccConnector(Connector):
    id = "bodacc"
    name = "BODACC (DILA)"
    description = (
        "Annonces légales commerciales : créations, modifications, ventes, radiations, "
        "procédures collectives (open data DILA, sans clé)."
    )
    required_settings = ()

    async def search(self, query: PersonQuery) -> list[Finding]:
        limit = max(0, self.settings.max_results_per_connector)
        if limit == 0:
            return []
        params: dict[str, Any] = {
            "where": _odsql_literal(query.full_name),
            "order_by": "dateparution DESC",
            "limit": min(MAX_LIMIT, max(limit * 2, 20)),
        }
        resp = await self.client.get(
            API_URL,
            params=params,
            headers={"User-Agent": self.settings.user_agent, "Accept": "application/json"},
            timeout=self.settings.http_timeout,
        )
        raise_for_status(resp, self.name)
        data = json_or_error(resp, self.name)
        records = data.get("results") if isinstance(data, dict) else None

        findings: list[Finding] = []
        for record in records or []:
            if not isinstance(record, dict):
                continue
            finding = self._parse(record, query)
            if finding is not None:
                findings.append(finding)
        return sort_by_hints(findings)[:limit]

    def _parse(self, record: dict[str, Any], query: PersonQuery) -> Finding | None:
        rec = {k: (_maybe_json(v) if k in _JSON_FIELDS else v) for k, v in record.items()}
        texts = [t for k in ("commercant", *_JSON_FIELDS) for t in _leaf_texts(rec.get(k))]
        # Les deux champs nom/prénom d'une personne physique sont séparés : on les recolle.
        for item in _leaf_dicts(rec.get("listepersonnes")):
            texts.append(f"{item.get('prenom') or ''} {item.get('nom') or ''}")
        if not any(_names_close(query, t) for t in texts):
            return None

        famille = clean(rec.get("familleavis_lib")) or clean(rec.get("familleavis")) or "Annonce"
        type_avis = clean(rec.get("typeavis_lib")) or clean(rec.get("typeavis"))
        date = clean(rec.get("dateparution"))
        tribunal = clean(rec.get("tribunal"))
        commercant = clean(rec.get("commercant"))
        city = clean(rec.get("ville"))
        jugement = rec.get("jugement") if isinstance(rec.get("jugement"), dict) else {}
        jugement_nature = clean(jugement.get("nature"))
        jugement_famille = clean(jugement.get("famille"))
        record_id = clean(rec.get("id"))
        url = clean(rec.get("url_complete")) or (
            ANNONCE_URL.format(id=record_id) if record_id else None
        )
        siren = _siren(rec.get("registre"))

        title = f"BODACC — {famille}" + (f" : {commercant}" if commercant else "")
        summary_parts = [
            type_avis,
            f"publiée le {date}" if date else None,
            f"BODACC {rec.get('publicationavis')}" if rec.get("publicationavis") else None,
            f"n° {rec.get('numeroannonce')}" if rec.get("numeroannonce") else None,
            tribunal,
            jugement_nature,
            f"{city} ({rec.get('cp')})" if city and rec.get("cp") else city,
        ]
        attributes: dict[str, Any] = {
            "announcement_family": famille,
            "announcement_type": type_avis,
            "publication_date": date,
            "bulletin": clean(rec.get("publicationavis")),
            "parution": clean(rec.get("parution")),
            "announcement_number": clean(rec.get("numeroannonce")),
            "tribunal": tribunal,
            "company_name": commercant,
            "siren": siren,
            "city": city,
            "postal_code": clean(rec.get("cp")),
            "department": clean(rec.get("departement_nom_officiel")),
            "judgment_nature": jugement_nature,
            "judgment_family": jugement_famille,
            "judgment_date": clean(jugement.get("date")),
            "collective_procedure": contains_tokens(famille, "procedures collectives")
            or contains_tokens(famille, "procedure collective"),
            "country": "FR",
        }
        attributes.update(hint_flags(query, company=commercant, city=city))
        return Finding(
            category=Category.LEGAL,
            title=title,
            summary=" · ".join(str(p) for p in summary_parts if p),
            url=url,
            published_at=parse_date(date),
            source=SourceRef(connector=self.id, name=self.name, url=url, license=LICENSE),
            attributes=attributes,
        )
