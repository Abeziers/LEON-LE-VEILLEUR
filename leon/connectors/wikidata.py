"""Wikidata — wbsearchentities + wbgetentities (humains uniquement : P31 = Q5), sans clé.

Endpoint : https://www.wikidata.org/w/api.php. Données sous licence CC0.
On n'extrait que ce que Wikidata publie lui-même, y compris les identifiants de réseaux
sociaux (P2002 X, P6634 LinkedIn, P2003 Instagram, P2013 Facebook, P2037 GitHub, P2397 YouTube).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from leon.connectors._webutils import (
    ConnectorError,
    clean_text,
    default_headers,
    json_or_error,
    safe_url,
)
from leon.connectors.base import Connector, register
from leon.models import Category, Finding, PersonQuery, SourceRef

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIDATA_LICENSE = "CC0"
LANGS = ("fr", "en")
MAX_CANDIDATES = 10
LABEL_BATCH = 50  # limite de wbgetentities

P_INSTANCE_OF = "P31"
Q_HUMAN = "Q5"
P_BIRTH_DATE = "P569"
P_OCCUPATION = "P106"
P_EMPLOYER = "P108"
P_NATIONALITY = "P27"
P_WEBSITE = "P856"

#: propriété -> (réseau, gabarit d'URL du profil)
SOCIAL_PROPS: dict[str, tuple[str, str]] = {
    "P2002": ("x", "https://x.com/{}"),
    "P6634": ("linkedin", "https://www.linkedin.com/in/{}"),
    "P2003": ("instagram", "https://www.instagram.com/{}/"),
    "P2013": ("facebook", "https://www.facebook.com/{}"),
    "P2037": ("github", "https://github.com/{}"),
    "P2397": ("youtube", "https://www.youtube.com/channel/{}"),
}


def _values(entity: dict[str, Any], prop: str) -> list[Any]:
    """Valeurs des déclarations non dépréciées d'une propriété."""
    out: list[Any] = []
    for claim in (entity.get("claims") or {}).get(prop) or []:
        if not isinstance(claim, dict) or claim.get("rank") == "deprecated":
            continue
        snak = claim.get("mainsnak") or {}
        if snak.get("snaktype") != "value":
            continue
        value = (snak.get("datavalue") or {}).get("value")
        if value is not None:
            out.append(value)
    return out


def _item_ids(entity: dict[str, Any], prop: str) -> list[str]:
    return [v["id"] for v in _values(entity, prop) if isinstance(v, dict) and v.get("id")]


def _strings(entity: dict[str, Any], prop: str) -> list[str]:
    return [v.strip() for v in _values(entity, prop) if isinstance(v, str) and v.strip()]


def _format_time(value: Any) -> str | None:
    """'+1965-03-12T00:00:00Z' + précision -> '1965-03-12' / '1965-03' / '1965'."""
    if not isinstance(value, dict) or not isinstance(value.get("time"), str):
        return None
    raw = value["time"]
    sign = "-" if raw.startswith("-") else ""
    date_part = raw.lstrip("+-").split("T", 1)[0]
    pieces = date_part.split("-")
    if len(pieces) != 3:
        return None
    year, month, day = pieces
    year = year.lstrip("0") or "0"
    precision = value.get("precision", 11)
    if precision >= 11 and day != "00":
        return f"{sign}{year}-{month}-{day}"
    if precision >= 10 and month != "00":
        return f"{sign}{year}-{month}"
    return f"{sign}{year}"


def _label(entity: dict[str, Any], kind: str = "labels") -> str | None:
    values = entity.get(kind) or {}
    for lang in (*LANGS, "mul"):
        v = (values.get(lang) or {}).get("value")
        if v:
            return str(v)
    for v in values.values():
        if isinstance(v, dict) and v.get("value"):
            return str(v["value"])
    return None


def entity_url(qid: str) -> str:
    return f"https://www.wikidata.org/wiki/{qid}"


@register
class WikidataConnector(Connector):
    id = "wikidata"
    name = "Wikidata"
    description = (
        "Fiche Wikidata des personnes publiques : naissance, profession, employeur, "
        "nationalité, site officiel et comptes sociaux publiés par Wikidata."
    )
    required_settings = ()

    async def _api(self, params: dict[str, str | int]) -> dict[str, Any]:
        params = {"format": "json", **params}
        resp = await self.client.get(
            WIKIDATA_API, params=params, headers=default_headers(self.settings)
        )
        data = json_or_error(resp, "Wikidata")
        if not isinstance(data, dict):
            return {}
        if isinstance(data.get("error"), dict):
            raise ConnectorError(f"Wikidata : {data['error'].get('info') or data['error']}")
        return data

    async def _entities(self, ids: list[str], props: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for i in range(0, len(ids), LABEL_BATCH):
            batch = ids[i : i + LABEL_BATCH]
            data = await self._api(
                {
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "props": props,
                    "languages": "|".join((*LANGS, "mul")),
                }
            )
            out.update(data.get("entities") or {})
        return out

    async def search(self, query: PersonQuery) -> list[Finding]:
        found = await self._api(
            {
                "action": "wbsearchentities",
                "search": query.full_name,
                "language": "fr",
                "uselang": "fr",
                "type": "item",
                "limit": MAX_CANDIDATES,
            }
        )
        ids = [r["id"] for r in found.get("search") or [] if isinstance(r, dict) and r.get("id")]
        if not ids:
            return []
        entities = await self._entities(ids, "labels|descriptions|claims|sitelinks/urls")
        humans = [
            (qid, entities[qid])
            for qid in ids
            if isinstance(entities.get(qid), dict)
            and Q_HUMAN in _item_ids(entities[qid], P_INSTANCE_OF)
        ]
        if not humans:
            return []

        ref_ids: list[str] = []
        for _, ent in humans:
            for prop in (P_OCCUPATION, P_EMPLOYER, P_NATIONALITY):
                ref_ids.extend(q for q in _item_ids(ent, prop) if q not in ref_ids)
        labels: dict[str, str] = {}
        if ref_ids:
            for qid, ent in (await self._entities(ref_ids, "labels")).items():
                if isinstance(ent, dict) and (lbl := _label(ent)):
                    labels[qid] = lbl

        def names(ent: dict[str, Any], prop: str) -> list[str]:
            return [labels.get(q, q) for q in _item_ids(ent, prop)]

        limit = self.settings.max_results_per_connector
        findings: list[Finding] = []
        for qid, ent in humans:
            if len(findings) >= limit:
                break
            url = entity_url(qid)
            label = _label(ent) or query.full_name
            description = _label(ent, "descriptions")
            sitelinks = ent.get("sitelinks") or {}
            wiki_urls = {
                lang: safe_url((sitelinks.get(f"{lang}wiki") or {}).get("url")) for lang in LANGS
            }
            socials = {
                network: handles
                for prop, (network, _) in SOCIAL_PROPS.items()
                if (handles := _strings(ent, prop))
            }
            websites = [u for u in (safe_url(s) for s in _strings(ent, P_WEBSITE)) if u]
            attributes: dict[str, Any] = {
                "wikidata_id": qid,
                "label": label,
                "description": description,
                "birth_date": next(
                    (d for d in map(_format_time, _values(ent, P_BIRTH_DATE)) if d), None
                ),
                "occupation": names(ent, P_OCCUPATION),
                "employer": names(ent, P_EMPLOYER),
                "nationality": names(ent, P_NATIONALITY),
                "official_website": websites[0] if websites else None,
                "wikipedia_fr": wiki_urls.get("fr"),
                "wikipedia_en": wiki_urls.get("en"),
            }
            for network, handles in socials.items():
                attributes[f"{network}_id"] = handles[0]
            source = SourceRef(connector=self.id, name=self.name, url=url, license=WIKIDATA_LICENSE)
            findings.append(
                Finding(
                    category=Category.ENCYCLOPEDIA,
                    title=f"{label} — Wikidata ({qid})",
                    summary=clean_text(description),
                    url=url,
                    source=source,
                    attributes=attributes,
                )
            )
            for prop, (network, template) in SOCIAL_PROPS.items():
                for handle in _strings(ent, prop)[:1]:
                    profile_url = safe_url(template.format(quote(handle, safe="@._-")))
                    if not profile_url or len(findings) >= limit:
                        continue
                    findings.append(
                        Finding(
                            category=Category.SOCIAL,
                            title=f"{label} — profil {network} ({handle})",
                            summary=f"Identifiant {network} publié sur Wikidata ({prop}).",
                            url=profile_url,
                            source=SourceRef(
                                connector=self.id,
                                name=self.name,
                                url=url,
                                license=WIKIDATA_LICENSE,
                            ),
                            attributes={
                                "network": network,
                                "handle": handle,
                                "wikidata_id": qid,
                                "wikidata_property": prop,
                            },
                        )
                    )
        return findings
