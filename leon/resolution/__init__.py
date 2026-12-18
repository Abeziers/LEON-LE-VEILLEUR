"""Résolution d'entité : normalisation, déduplication, score de pertinence et tri.

Contrat : ``process(findings, query) -> list[Finding]`` (voir docs/ARCHITECTURE.md).
Les entrées ne sont jamais modifiées : on travaille sur des copies.
"""

from __future__ import annotations

from datetime import UTC, datetime

from leon.models import Category, Finding, PersonQuery

from .dedup import deduplicate
from .normalize import NameModel, canonical_url, normalize_text
from .scoring import REASONS_KEY, score

__all__ = ["CATEGORY_ORDER", "canonical_url", "normalize_text", "process"]

# Départage à pertinence égale : sources structurées / officielles d'abord.
CATEGORY_ORDER: dict[Category, int] = {
    Category.COMPANY: 0,
    Category.LEGAL: 1,
    Category.ENCYCLOPEDIA: 2,
    Category.NEWS: 3,
    Category.SOCIAL: 4,
    Category.CODE: 5,
    Category.WEB: 6,
}


def _timestamp(dt: datetime | None) -> float:
    if dt is None:
        return float("-inf")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def _sort_key(f: Finding) -> tuple[float, int, float]:
    return (
        -(f.relevance or 0.0),
        CATEGORY_ORDER.get(f.category, len(CATEGORY_ORDER)),
        -_timestamp(f.published_at),
    )


def process(findings: list[Finding], query: PersonQuery) -> list[Finding]:
    """Déduplique, note (``relevance`` + ``attributes["relevance_reasons"]``) et trie."""
    if not findings:
        return []
    # Ignore d'éventuelles raisons d'un traitement précédent (idempotence).
    cleaned = [
        f.model_copy(update={"attributes": {k: v for k, v in f.attributes.items()
                                            if k != REASONS_KEY}})
        if REASONS_KEY in f.attributes
        else f
        for f in findings
    ]  # fmt: skip
    model = NameModel.from_names(query.first_name, query.last_name)
    name_tokens = frozenset(normalize_text(query.full_name).split())
    merged = deduplicate(cleaned, name_tokens)
    scored = [score(f, query, model) for f in merged]
    # sorted() est stable : à clé égale, l'ordre d'apparition est conservé.
    return sorted(scored, key=_sort_key)
