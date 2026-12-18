"""Utilitaires partagés par les connecteurs web / actualités / encyclopédie / code / social.

Module interne (préfixe ``_``) : ne contient aucun connecteur.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from pydantic import HttpUrl, TypeAdapter, ValidationError

from leon.config import Settings
from leon.models import PersonQuery


class ConnectorError(RuntimeError):
    """Erreur d'API lisible, sans fuite de clé (jamais l'URL complète dans le message)."""


_HTTP_URL = TypeAdapter(HttpUrl)
_BLOCK_TAG_RE = re.compile(r"<\s*(?:br|/?p|/?div|/?li|/?tr|/?td|/?h[1-6])\b[^>]*>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def default_headers(settings: Settings, **extra: str) -> dict[str, str]:
    headers = {"User-Agent": settings.user_agent, "Accept": "application/json"}
    headers.update(extra)
    return headers


def quoted_name(query: PersonQuery) -> str:
    return f'"{query.full_name}"'


def build_query(query: PersonQuery, *, hints: bool = True) -> str:
    """Nom complet entre guillemets (obligatoire), indices non guillemetés (affinent le classement).

    Les indices ne sont pas mis entre guillemets pour ne pas trop restreindre les résultats.
    """
    parts = [quoted_name(query)]
    if hints:
        if query.company:
            parts.append(query.company.strip())
        if query.city:
            parts.append(query.city.strip())
        parts.extend(k.strip() for k in query.keywords if k and k.strip())
    return " ".join(p for p in parts if p)


def clean_text(value: Any) -> str | None:
    """Retire les balises HTML, décode les entités et normalise les espaces."""
    if not value or not isinstance(value, str):
        return None
    text = html.unescape(_TAG_RE.sub("", _BLOCK_TAG_RE.sub(" ", value)))
    text = _WS_RE.sub(" ", text).strip()
    return text or None


def safe_url(value: Any) -> str | None:
    """Retourne l'URL si elle est http(s) valide, sinon None."""
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if not value.lower().startswith(("http://", "https://")):
        return None
    try:
        _HTTP_URL.validate_python(value)
    except ValidationError:
        return None
    return value


def parse_date(value: Any) -> datetime | None:
    """Parse ISO 8601 (avec ou sans 'Z') ou RFC 822 ; renvoie un datetime aware (UTC par défaut)."""
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def check_response(resp: httpx.Response, service: str) -> None:
    """Lève ConnectorError avec un message clair si la réponse est en erreur.

    N'inclut jamais l'URL de la requête (elle peut contenir une clé API en paramètre).
    """
    if resp.is_success:
        return
    detail = ""
    try:
        data = resp.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            detail = str(err.get("detail") or err.get("message") or err.get("code") or "")
        elif isinstance(err, str):
            detail = err
        elif isinstance(data.get("errors"), list) and data["errors"]:
            detail = str(data["errors"][0])
        detail = detail or str(data.get("message") or "")
    reasons = {
        401: "authentification refusée (clé API invalide ?)",
        403: "accès refusé ou quota dépassé",
        429: "limite de requêtes atteinte",
    }
    reason = reasons.get(resp.status_code, f"HTTP {resp.status_code}")
    msg = f"{service} : {reason}"
    if detail:
        msg += f" — {detail[:200]}"
    raise ConnectorError(msg)


def json_or_error(resp: httpx.Response, service: str) -> Any:
    check_response(resp, service)
    try:
        return resp.json()
    except ValueError as exc:
        raise ConnectorError(f"{service} : réponse JSON invalide") from exc
