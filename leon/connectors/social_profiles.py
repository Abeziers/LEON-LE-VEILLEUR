"""Découverte de profils publics (réseaux sociaux / professionnels) via les moteurs de recherche.

Garde-fou : on n'accède JAMAIS aux pages de profil. Seules les métadonnées renvoyées par l'API
du moteur (titre, extrait, URL publique) sont utilisées. Moteur : Brave si configuré, sinon
Google Custom Search ; sinon le connecteur est ignoré.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from leon.connectors._webutils import ConnectorError, quoted_name
from leon.connectors.base import Connector, ConnectorSkipped, register
from leon.connectors.brave import SearchHit, brave_search
from leon.connectors.google_cse import google_cse_search
from leon.models import Category, Finding, PersonQuery, SourceRef


@dataclass(frozen=True, slots=True)
class Network:
    key: str  # identifiant du réseau (attribut "network")
    label: str  # nom lisible
    site: str  # opérateur site: utilisé dans la requête
    hosts: tuple[str, ...]  # domaines (sous-domaines inclus)
    #: extrait le handle depuis le chemin de l'URL ; None si ce n'est pas une page de profil
    parse: Callable[[str, str], str | None]


def _seg(path: str) -> list[str]:
    return [unquote(s) for s in path.split("/") if s]


_HANDLE_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_X_RESERVED = {
    "search",
    "hashtag",
    "i",
    "intent",
    "home",
    "share",
    "explore",
    "settings",
    "login",
    "signup",
    "messages",
    "notifications",
    "tos",
    "privacy",
    "compose",
}
_IG_RESERVED = {"p", "reel", "reels", "explore", "stories", "tv", "accounts", "about", "direct"}
_FB_RESERVED = {
    "groups",
    "events",
    "watch",
    "share",
    "sharer",
    "sharer.php",
    "photo",
    "photo.php",
    "posts",
    "story.php",
    "permalink.php",
    "hashtag",
    "marketplace",
    "login",
    "help",
    "pages",
    "public",
    "search",
    "reel",
    "videos",
}


def _linkedin(path: str, query: str) -> str | None:
    s = _seg(path)
    return s[1] if len(s) >= 2 and s[0] == "in" else None


def _x(path: str, query: str) -> str | None:
    s = _seg(path)
    if not s or s[0].lower() in _X_RESERVED:
        return None
    return s[0] if re.fullmatch(r"[A-Za-z0-9_]{1,15}", s[0]) else None


def _instagram(path: str, query: str) -> str | None:
    s = _seg(path)
    if not s or s[0].lower() in _IG_RESERVED:
        return None
    return s[0] if re.fullmatch(r"[A-Za-z0-9._]{1,30}", s[0]) else None


def _facebook(path: str, query: str) -> str | None:
    s = _seg(path)
    if not s:
        return None
    if s[0] == "profile.php":
        m = re.search(r"(?:^|&)id=(\d+)", query)
        return m.group(1) if m else None
    if s[0] == "people" and len(s) >= 3:
        return s[2]  # /people/Prenom-Nom/<id>
    if s[0].lower() in _FB_RESERVED:
        return None
    return s[0] if _HANDLE_RE.fullmatch(s[0]) else None


def _youtube(path: str, query: str) -> str | None:
    s = _seg(path)
    if not s:
        return None
    if s[0].startswith("@"):
        return s[0]
    if s[0] in {"c", "channel", "user"} and len(s) >= 2:
        return s[1]
    return None


def _tiktok(path: str, query: str) -> str | None:
    s = _seg(path)
    return s[0] if s and s[0].startswith("@") and len(s[0]) > 1 else None


def _medium(path: str, query: str) -> str | None:
    s = _seg(path)
    return s[0] if s and s[0].startswith("@") and len(s[0]) > 1 else None


def _malt(path: str, query: str) -> str | None:
    s = _seg(path)
    return s[1] if len(s) >= 2 and s[0] == "profile" else None


def _viadeo(path: str, query: str) -> str | None:
    s = _seg(path)
    if s and len(s[0]) == 2 and len(s) > 1:  # préfixe de langue /fr/
        s = s[1:]
    return s[1] if len(s) >= 2 and s[0] in {"profile", "p"} else None


def _doctolib(path: str, query: str) -> str | None:
    s = _seg(path)
    # /<specialite>/<ville>/<prenom-nom>
    return s[2] if len(s) >= 3 and not s[0].startswith(("search", "etablissement")) else None


def _societe(path: str, query: str) -> str | None:
    s = _seg(path)
    if len(s) >= 2 and s[0] == "dirigeant":
        return s[1].removesuffix(".html")
    return None


NETWORKS: tuple[Network, ...] = (
    Network("linkedin", "LinkedIn", "site:linkedin.com/in", ("linkedin.com",), _linkedin),
    Network("x", "X (Twitter)", "site:x.com", ("x.com", "twitter.com"), _x),
    Network("x", "X (Twitter)", "site:twitter.com", ("twitter.com",), _x),
    Network("instagram", "Instagram", "site:instagram.com", ("instagram.com",), _instagram),
    Network("facebook", "Facebook", "site:facebook.com", ("facebook.com",), _facebook),
    Network("youtube", "YouTube", "site:youtube.com", ("youtube.com",), _youtube),
    Network("tiktok", "TikTok", "site:tiktok.com", ("tiktok.com",), _tiktok),
    Network("medium", "Medium", "site:medium.com", ("medium.com",), _medium),
    Network("malt", "Malt", "site:malt.fr", ("malt.fr", "malt.com"), _malt),
    Network("viadeo", "Viadeo", "site:viadeo.com", ("viadeo.com",), _viadeo),
    Network("doctolib", "Doctolib", "site:doctolib.fr", ("doctolib.fr",), _doctolib),
    Network(
        "societe_com",
        "Societe.com (dirigeant)",
        "site:societe.com/dirigeant",
        ("societe.com",),
        _societe,
    ),
)

#: nombre d'opérateurs site: combinés par requête (OR)
SITES_PER_QUERY = 4


def classify_url(url: str) -> tuple[Network, str | None] | None:
    """Identifie le réseau d'une URL et en extrait le handle ; None si réseau inconnu
    ou si l'URL n'est pas une page de profil (publication, recherche, etc.)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    for net in NETWORKS:
        if not any(host == h or host.endswith("." + h) for h in net.hosts):
            continue
        # sous-domaine Medium : <handle>.medium.com
        if net.key == "medium" and host.endswith(".medium.com") and host != "www.medium.com":
            sub = host.removesuffix(".medium.com")
            if sub not in {"www", "help", "policy", "blog"}:
                return net, sub
        handle = net.parse(parts.path, parts.query)
        return (net, handle) if handle else None
    return None


def build_site_queries(query: PersonQuery) -> list[str]:
    sites: list[str] = []
    for net in NETWORKS:
        if net.site not in sites:
            sites.append(net.site)
    name = quoted_name(query)
    return [
        f"{name} ({' OR '.join(sites[i : i + SITES_PER_QUERY])})"
        for i in range(0, len(sites), SITES_PER_QUERY)
    ]


@register
class SocialProfilesConnector(Connector):
    id = "social_profiles"
    name = "Profils publics (moteurs de recherche)"
    description = (
        "Profils publics LinkedIn, X, Instagram, Facebook, YouTube, TikTok, Medium, Malt, "
        "Viadeo, Doctolib, Societe.com… découverts via Brave Search ou Google CSE "
        "(métadonnées du moteur uniquement, aucune visite des profils)."
    )
    # Brave OU Google CSE : la vérification est faite dans is_configured()
    required_settings = ()

    def _engine(self) -> str | None:
        if self.settings.brave_api_key:
            return "brave"
        if self.settings.google_cse_api_key and self.settings.google_cse_cx:
            return "google_cse"
        return None

    def is_configured(self) -> bool:
        return self._engine() is not None

    async def _run(self, engine: str, q: str, limit: int, country: str | None) -> list[SearchHit]:
        if engine == "brave":
            return await brave_search(
                self.client, self.settings, q, limit=limit, country=country, search_lang=None
            )
        return await google_cse_search(
            self.client, self.settings, q, limit=limit, country=country, language="fr"
        )

    async def search(self, query: PersonQuery) -> list[Finding]:
        engine = self._engine()
        if engine is None:
            raise ConnectorSkipped(
                "Nécessite LEON_BRAVE_API_KEY ou LEON_GOOGLE_CSE_API_KEY + LEON_GOOGLE_CSE_CX"
            )
        engine_name = "Brave Search" if engine == "brave" else "Google Programmable Search"
        limit = self.settings.max_results_per_connector
        per_query = min(20 if engine == "brave" else 10, max(1, limit))
        findings: list[Finding] = []
        seen: set[str] = set()
        errors: list[str] = []
        for q in build_site_queries(query):
            if len(findings) >= limit:
                break
            try:
                hits = await self._run(engine, q, per_query, query.country)
            except ConnectorError as exc:
                errors.append(str(exc))
                continue
            for hit in hits:
                classified = classify_url(hit.url)
                if not classified or hit.url in seen:
                    continue
                net, handle = classified
                seen.add(hit.url)
                findings.append(
                    Finding(
                        category=Category.SOCIAL,
                        title=hit.title,
                        summary=hit.snippet,
                        url=hit.url,
                        published_at=hit.published_at,
                        source=SourceRef(
                            connector=self.id,
                            name=f"{net.label} via {engine_name}",
                            url=hit.url,
                        ),
                        attributes={
                            "network": net.key,
                            "handle": handle,
                            "search_engine": engine,
                        },
                    )
                )
                if len(findings) >= limit:
                    break
        if errors and not findings:
            raise ConnectorError(errors[0])
        return findings
