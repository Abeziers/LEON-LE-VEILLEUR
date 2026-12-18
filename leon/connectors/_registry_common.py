"""Utilitaires partagés par les connecteurs de registres (entreprises / annonces légales)."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any

import httpx

from leon.models import Finding, PersonQuery

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def norm(value: Any) -> str:
    """Minuscules, sans accents, ponctuation remplacée par des espaces."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return _NON_ALNUM.sub(" ", text).strip()


def tokens(value: Any) -> list[str]:
    return norm(value).split()


def contains_tokens(haystack: Any, needle: Any) -> bool:
    """Vrai si tous les mots de `needle` apparaissent (dans l'ordre) comme mots de `haystack`."""
    n = norm(needle)
    if not n:
        return False
    return f" {n} " in f" {norm(haystack)} "


def last_name_matches(query: PersonQuery, candidate: Any) -> bool:
    return contains_tokens(candidate, query.last_name)


def first_name_matches(query: PersonQuery, candidate: Any) -> bool:
    """Le premier prénom demandé figure parmi les prénoms du candidat (insensible aux accents)."""
    wanted = tokens(query.first_name)
    if not wanted:
        return True
    return wanted[0] in tokens(candidate)


def person_matches(query: PersonQuery, first: Any, last: Any) -> bool:
    return last_name_matches(query, last) and first_name_matches(query, first)


def hint_flags(
    query: PersonQuery, *, company: Any = None, city: Any = None
) -> dict[str, bool | None]:
    """Indique si les indices de la requête (entreprise, ville) recoupent le résultat."""
    flags: dict[str, bool | None] = {}
    if query.company:
        flags["company_match"] = bool(company) and (
            contains_tokens(company, query.company) or contains_tokens(query.company, company)
        )
    if query.city:
        flags["city_match"] = bool(city) and contains_tokens(city, query.city)
    return flags


def hint_score(finding: Finding) -> int:
    attrs = finding.attributes
    return int(attrs.get("company_match") is True) * 2 + int(attrs.get("city_match") is True)


def sort_by_hints(findings: list[Finding]) -> list[Finding]:
    """Tri stable : les résultats qui recoupent les indices de la requête d'abord."""
    return sorted(findings, key=hint_score, reverse=True)


def parse_date(value: Any) -> datetime | None:
    """Accepte 'AAAA-MM-JJ', 'AAAA-MM' ou un ISO 8601 complet ; renvoie un datetime UTC."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(text[: len(fmt) + 2], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def clean(value: Any) -> str | None:
    """Chaîne nettoyée ou None (ignore '[ND]' = non diffusible)."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text or text.upper() in {"[ND]", "ND", "NONE", "NULL"}:
        return None
    return text


def join(*parts: Any, sep: str = " ") -> str | None:
    items = [p for p in (clean(x) for x in parts) if p]
    return sep.join(items) or None


def raise_for_status(resp: httpx.Response, source: str) -> None:
    """Lève une RuntimeError lisible, sans exposer l'URL (qui peut contenir une clé API)."""
    if resp.is_success:
        return
    code = resp.status_code
    if code in (401, 403):
        raise RuntimeError(
            f"{source} : authentification refusée (HTTP {code}), vérifier la clé API"
        )
    if code == 429:
        raise RuntimeError(f"{source} : quota ou limite de débit atteint (HTTP 429)")
    raise RuntimeError(f"{source} : erreur HTTP {code}")


def json_or_error(resp: httpx.Response, source: str) -> Any:
    try:
        return resp.json()
    except ValueError as exc:
        raise RuntimeError(f"{source} : réponse JSON invalide") from exc
