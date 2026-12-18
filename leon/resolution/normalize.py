"""Normalisation des noms de personnes et des URL.

Tout est insensible aux accents, à la casse et à la ponctuation (via ``unidecode``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from unidecode import unidecode

# Particules nobiliaires / patronymiques ignorées lors de la comparaison des noms.
PARTICLES: frozenset[str] = frozenset(
    {
        "de", "du", "des", "d", "la", "le", "les", "l",
        "van", "von", "der", "den", "ter", "ten", "zu",
        "da", "das", "do", "dos", "di", "del", "della", "dei", "lo",
        "y", "e", "af", "av", "mac", "st", "saint", "sainte",
    }
)  # fmt: skip

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_text(text: str | None) -> str:
    """Translittère en ASCII, minuscule, remplace toute ponctuation par une espace."""
    if not text:
        return ""
    return _NON_ALNUM.sub(" ", unidecode(text).lower()).strip()


def tokens(text: str | None) -> list[str]:
    return normalize_text(text).split()


def _core(toks: list[str]) -> list[str]:
    """Retire les particules ; si le nom n'est fait que de particules, on le garde tel quel."""
    core = [t for t in toks if t not in PARTICLES]
    return core or toks


class NameMatch(IntEnum):
    """Niveau de correspondance du nom recherché dans un texte (ordre = force)."""

    NONE = 0
    LAST_ONLY = 1  # seul le nom de famille
    INITIALS = 2  # « J. Dupont », « Dupont J. P. »
    PARTIAL_FIRST = 3  # « Jean Dupont » pour « Jean-Pierre Dupont »
    FULL = 4  # prénom(s) + nom, dans un ordre ou l'autre


@dataclass(frozen=True)
class NameModel:
    """Représentation normalisée du nom recherché."""

    first_variants: tuple[tuple[str, ...], ...]  # ("jean","pierre") et ("jeanpierre",)
    last_variants: tuple[tuple[str, ...], ...]  # ("fontaine",) et ("delafontaine",)
    first_tokens: tuple[str, ...]
    initials: frozenset[tuple[str, ...]]  # ("j",), ("j","p"), ("jp",)
    kept_particles: frozenset[str] = frozenset()  # particules qui font partie du nom lui-même

    @classmethod
    def from_names(cls, first_name: str, last_name: str) -> NameModel:
        f_raw = tokens(first_name)
        l_raw = tokens(last_name)
        f_core = _core(f_raw)
        l_core = _core(l_raw)

        first_variants: list[tuple[str, ...]] = [tuple(f_core)]
        if len(f_core) > 1:
            first_variants.append(("".join(f_core),))
        last_variants: list[tuple[str, ...]] = [tuple(l_core)]
        if len(l_raw) > 1:
            joined = ("".join(l_raw),)
            if joined not in last_variants:
                last_variants.append(joined)
            if len(l_core) > 1:
                last_variants.append(("".join(l_core),))

        initials: set[tuple[str, ...]] = set()
        if f_core:
            letters = tuple(t[0] for t in f_core)
            initials.add(letters[:1])
            initials.add(letters)
            initials.add(("".join(letters),))
        used = {t for v in (*first_variants, *last_variants) for t in v}
        return cls(
            kept_particles=frozenset(used & PARTICLES),
            first_variants=tuple(first_variants),
            last_variants=tuple(last_variants),
            first_tokens=tuple(f_core),
            initials=frozenset(initials),
        )

    def match(self, text: str | None) -> NameMatch:
        """Meilleur niveau de correspondance du nom dans ``text``."""
        toks = [t for t in tokens(text) if t not in PARTICLES or t in self.kept_particles]
        if not toks:
            return NameMatch.NONE
        best = NameMatch.NONE
        for last in self.last_variants:
            if not last:
                continue
            for pos in _find_all(toks, last):
                best = max(best, NameMatch.LAST_ONLY)
                before = toks[:pos]
                after = toks[pos + len(last) :]
                if any(_ends_with(before, fv) or _starts_with(after, fv)
                       for fv in self.first_variants if fv):  # fmt: skip
                    return NameMatch.FULL
                if len(self.first_tokens) > 1 and any(
                    (before and before[-1] == ft) or (after and after[0] == ft)
                    for ft in self.first_tokens
                ):
                    best = max(best, NameMatch.PARTIAL_FIRST)
                    continue
                if any(_ends_with(before, ini) or _starts_with(after, ini)
                       for ini in self.initials):  # fmt: skip
                    best = max(best, NameMatch.INITIALS)
        return best

    def match_parts(self, first: str | None, last: str | None) -> NameMatch:
        """Champs prénom(s) / nom séparés (registres) : « Jean Pierre Marcel » + « DUPONT »."""
        last_toks = tuple(t for t in tokens(last) if t not in PARTICLES or t in self.kept_particles)
        if not last_toks or last_toks not in self.last_variants:
            return NameMatch.NONE
        first_toks = [t for t in tokens(first) if t not in PARTICLES]
        if any(_starts_with(first_toks, fv) for fv in self.first_variants if fv):
            return NameMatch.FULL
        if len(self.first_tokens) > 1 and first_toks and first_toks[0] in self.first_tokens:
            return NameMatch.PARTIAL_FIRST
        if any(_starts_with(first_toks, ini) for ini in self.initials):
            return NameMatch.INITIALS
        return NameMatch.LAST_ONLY


def _find_all(haystack: list[str], needle: tuple[str, ...]) -> list[int]:
    n = len(needle)
    return [i for i in range(len(haystack) - n + 1) if tuple(haystack[i : i + n]) == needle]


def _ends_with(seq: list[str], suffix: tuple[str, ...]) -> bool:
    return len(seq) >= len(suffix) and tuple(seq[len(seq) - len(suffix) :]) == suffix


def _starts_with(seq: list[str], prefix: tuple[str, ...]) -> bool:
    return len(seq) >= len(prefix) and tuple(seq[: len(prefix)]) == prefix


def contains_phrase(text: str | None, phrase: str | None) -> bool:
    """Vrai si ``phrase`` (normalisée) apparaît comme suite de mots entiers dans ``text``."""
    needle = tuple(tokens(phrase))
    if not needle:
        return False
    return bool(_find_all(tokens(text), needle))


# --------------------------------------------------------------------------- URL

_TRACKING_PARAMS = frozenset(
    {
        "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "igshid",
        "mc_cid", "mc_eid", "_ga", "_gl", "ref_src", "ref_url", "trk", "trkinfo",
        "originalsubdomain", "si", "spm",
    }
)  # fmt: skip


def _is_tracking(key: str) -> bool:
    k = key.lower()
    return k.startswith("utm_") or k in _TRACKING_PARAMS


def canonical_url(url: object | None) -> str | None:
    """Forme canonique d'une URL, utilisée comme clé de déduplication.

    - schéma http/https unifié en https, hôte en minuscules, ``www.`` et port par défaut retirés ;
    - sous-domaines pays LinkedIn (``fr.linkedin.com``) → ``linkedin.com`` ;
      sous-domaines mobiles (``m.``, ``mobile.``, ``fr.m.wikipedia.org``) retirés ;
    - paramètres de suivi supprimés (utm_*, fbclid, gclid...), autres triés ;
    - fragment et slash final supprimés.
    """
    if url is None:
        return None
    raw = str(url).strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        scheme = "https"
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port
    if host.startswith("www."):
        host = host[4:]
    labels = host.split(".")
    if len(labels) > 2 and labels[0] in ("m", "mobile"):
        labels = labels[1:]
    if len(labels) > 2 and labels[1] == "m":  # fr.m.wikipedia.org
        labels = [labels[0], *labels[2:]]
    host = ".".join(labels)
    if host.endswith(".linkedin.com"):
        host = "linkedin.com"
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"

    path = re.sub(r"/{2,}", "/", parts.path or "")
    path = path.rstrip("/")
    query_items = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if not _is_tracking(k)]  # fmt: skip
    query = urlencode(sorted(query_items))
    return urlunsplit((scheme, netloc, path, query, ""))


def url_host(url: object | None) -> str | None:
    canon = canonical_url(url)
    if not canon:
        return None
    return urlsplit(canon).hostname
