"""Déduplication des résultats.

Trois règles de regroupement (union-find, donc transitives) :

1. même URL canonique (voir :func:`canonical_url`) ;
2. résultats ``COMPANY`` portant le même SIREN (et la même fonction / qualité si connue),
   quel que soit le connecteur ;
3. titres quasi identiques dans la même catégorie (rapidfuzz, seuil conservateur), avec
   garde-fous contre la fusion d'homonymes.

Pour chaque groupe, le résultat le plus riche devient le principal ; les attributs des autres
complètent les siens sans écraser de valeur non vide, et leurs ``SourceRef`` sont ajoutées à
``also_seen_in`` (sans doublon).
"""

from __future__ import annotations

from collections import defaultdict

from rapidfuzz import fuzz

from leon.models import Category, Finding, SourceRef

from .normalize import canonical_url, normalize_text, url_host

TITLE_SIMILARITY_THRESHOLD = 95.0
# Nombre minimal de mots (hors nom de la personne) pour autoriser la fusion floue de titres :
# deux titres « Jean Dupont » ne disent rien sur l'identité des pages.
MIN_TITLE_CONTENT_TOKENS = 3
# Catégories où un titre identique ne prouve rien (profils homonymes, dépôts homonymes).
NO_FUZZY_CATEGORIES = frozenset({Category.SOCIAL, Category.CODE})
MAX_DATE_GAP_DAYS = 7

ROLE_KEYS = ("role", "fonction", "qualite", "qualité", "function", "position")
IDENTITY_KEYS = ("siren", "siret", "handle", "username", "wikidata_id", "qid")


def _is_empty(value: object) -> bool:
    return value is None or value == "" or value == [] or value == {}


def siren_of(finding: Finding) -> str | None:
    for key in ("siren", "siret"):
        value = finding.attributes.get(key)
        if _is_empty(value) or isinstance(value, bool | list):
            continue
        digits = "".join(c for c in str(value) if c.isdigit())
        if len(digits) >= 9:
            return digits[:9]
    return None


def role_of(finding: Finding) -> str | None:
    for key in ROLE_KEYS:
        value = finding.attributes.get(key)
        if isinstance(value, str) and value.strip():
            return normalize_text(value)
    return None


def richness(finding: Finding) -> float:
    """Score de « richesse » pour choisir le résultat principal d'un groupe."""
    attrs = sum(1 for v in finding.attributes.values() if not _is_empty(v))
    summary = finding.summary or ""
    return (
        attrs
        + (2 if summary.strip() else 0)
        + min(len(summary), 1000) / 1000
        + (0.5 if finding.url else 0)
        + (0.25 if finding.published_at else 0)
    )


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _title_content(title: str, name_tokens: frozenset[str]) -> list[str]:
    return [t for t in normalize_text(title).split() if t not in name_tokens]


def _conflicting(a: Finding, b: Finding) -> bool:
    """Indices forts que deux résultats aux titres proches désignent des choses différentes."""
    ua, ub = canonical_url(a.url), canonical_url(b.url)
    if ua and ub and ua != ub and url_host(a.url) == url_host(b.url):
        return True  # deux pages distinctes du même site
    for key in IDENTITY_KEYS:
        va, vb = a.attributes.get(key), b.attributes.get(key)
        if not _is_empty(va) and not _is_empty(vb) and str(va).lower() != str(vb).lower():
            return True
    if a.published_at and b.published_at:
        da, db = a.published_at, b.published_at
        if (da.tzinfo is None) != (db.tzinfo is None):
            da, db = da.replace(tzinfo=None), db.replace(tzinfo=None)
        if abs((da - db).days) > MAX_DATE_GAP_DAYS:
            return True
    return False


def _group(findings: list[Finding], name_tokens: frozenset[str]) -> list[list[int]]:
    uf = _UnionFind(len(findings))

    # 1. URL canonique
    by_url: dict[str, int] = {}
    for i, f in enumerate(findings):
        key = canonical_url(f.url)
        if key is None:
            continue
        if key in by_url:
            uf.union(by_url[key], i)
        else:
            by_url[key] = i

    # 2. SIREN (+ fonction) pour les résultats « entreprise »
    by_siren: dict[str, list[int]] = defaultdict(list)
    for i, f in enumerate(findings):
        if f.category == Category.COMPANY and (siren := siren_of(f)):
            by_siren[siren].append(i)
    for members in by_siren.values():
        by_role: dict[str | None, list[int]] = defaultdict(list)
        for i in members:
            by_role[role_of(findings[i])].append(i)
        for idxs in by_role.values():
            for j in idxs[1:]:
                uf.union(idxs[0], j)
        roles = [r for r in by_role if r is not None]
        # Les résultats sans fonction ne rejoignent un groupe que s'il est le seul possible.
        if None in by_role and len(roles) == 1:
            uf.union(by_role[None][0], by_role[roles[0]][0])

    # 3. Titres quasi identiques, même catégorie
    contents = [_title_content(f.title, name_tokens) for f in findings]
    for i in range(len(findings)):
        fi = findings[i]
        if fi.category in NO_FUZZY_CATEGORIES or len(contents[i]) < MIN_TITLE_CONTENT_TOKENS:
            continue
        for j in range(i + 1, len(findings)):
            fj = findings[j]
            if fj.category != fi.category or len(contents[j]) < MIN_TITLE_CONTENT_TOKENS:
                continue
            if uf.find(i) == uf.find(j):
                continue
            score = fuzz.token_sort_ratio(normalize_text(fi.title), normalize_text(fj.title))
            if score >= TITLE_SIMILARITY_THRESHOLD and not _conflicting(fi, fj):
                uf.union(i, j)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(findings)):
        groups[uf.find(i)].append(i)
    return sorted(groups.values(), key=lambda g: g[0])


def _source_key(ref: SourceRef) -> tuple[str, str]:
    return (ref.connector, canonical_url(ref.url) or ref.name)


def merge(group: list[Finding]) -> Finding:
    """Fusionne un groupe de doublons en un seul ``Finding`` (copie, entrées non modifiées)."""
    best_idx = max(range(len(group)), key=lambda k: (richness(group[k]), -k))
    primary = group[best_idx].model_copy(deep=True)
    others = [f for k, f in enumerate(group) if k != best_idx]

    seen = {_source_key(primary.source)}
    also: list[SourceRef] = []
    for ref in primary.also_seen_in:
        if _source_key(ref) not in seen:
            seen.add(_source_key(ref))
            also.append(ref)

    for other in others:
        for key, value in other.attributes.items():
            if _is_empty(primary.attributes.get(key)) and not _is_empty(value):
                primary.attributes[key] = list(value) if isinstance(value, list) else value
        if not (primary.summary or "").strip() and other.summary:
            primary.summary = other.summary
        if primary.url is None and other.url is not None:
            primary.url = other.url
        if primary.published_at is None and other.published_at is not None:
            primary.published_at = other.published_at
        for ref in (other.source, *other.also_seen_in):
            if _source_key(ref) not in seen:
                seen.add(_source_key(ref))
                also.append(ref.model_copy(deep=True))

    primary.also_seen_in = also
    return primary


def deduplicate(
    findings: list[Finding], name_tokens: frozenset[str] = frozenset()
) -> list[Finding]:
    """Regroupe les doublons et renvoie une copie fusionnée par groupe (ordre d'apparition)."""
    return [merge([findings[i] for i in g]) for g in _group(findings, name_tokens)]
