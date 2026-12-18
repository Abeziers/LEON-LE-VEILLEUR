"""Orchestration d'une recherche : lance les connecteurs en parallèle et agrège les résultats."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from leon.config import Settings, get_settings
from leon.connectors import base
from leon.models import ConnectorStatus, Finding, PersonQuery, Purpose, Report

logger = logging.getLogger(__name__)

#: marge ajoutée à settings.http_timeout pour le délai maximal d'un connecteur (secondes)
CONNECTOR_TIMEOUT_MARGIN = 5.0


def select_connectors(connector_ids: list[str] | None = None) -> dict[str, type[base.Connector]]:
    """Retourne les classes de connecteurs à lancer. Lève ValueError pour un id inconnu."""
    available = base.registry()
    if connector_ids is None:
        return available
    unknown = [cid for cid in connector_ids if cid not in available]
    if unknown:
        raise ValueError(f"Connecteur(s) inconnu(s) : {', '.join(unknown)}")
    return {cid: available[cid] for cid in dict.fromkeys(connector_ids)}


def connector_info(cls: type[base.Connector], settings: Settings) -> dict[str, Any]:
    """Description publique d'un connecteur (pour l'API et la CLI)."""
    try:
        configured = cls(settings, None).is_configured()  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        configured = False
    return {
        "id": cls.id,
        "name": cls.name,
        "description": cls.description,
        "configured": bool(configured),
        "required_settings": list(cls.required_settings),
    }


def _resolve(findings: list[Finding], query: PersonQuery) -> list[Finding]:
    """Délègue à leon.resolution.process (import paresseux)."""
    from leon import resolution

    process = getattr(resolution, "process", None)
    if process is None:  # pragma: no cover - module de résolution pas encore intégré
        logger.warning("leon.resolution.process indisponible : résultats non dédupliqués")
        return findings
    return process(findings, query)


async def _run_one(
    cls: type[base.Connector],
    settings: Settings,
    client: httpx.AsyncClient,
    query: PersonQuery,
    timeout: float,
) -> tuple[list[Finding], ConnectorStatus]:
    start = time.perf_counter()
    cid = getattr(cls, "id", cls.__name__)

    def elapsed() -> int:
        return int((time.perf_counter() - start) * 1000)

    try:
        connector = cls(settings, client)
        findings = await asyncio.wait_for(connector.search(query), timeout=timeout)
    except base.ConnectorSkipped as exc:
        return [], ConnectorStatus(
            connector=cid,
            ok=False,
            skipped=True,
            message=str(exc) or "Connecteur non configuré",
            duration_ms=elapsed(),
        )
    except TimeoutError:
        return [], ConnectorStatus(
            connector=cid,
            ok=False,
            message=f"Délai dépassé ({timeout:.0f} s)",
            duration_ms=elapsed(),
        )
    except Exception as exc:  # noqa: BLE001 - un connecteur ne doit jamais casser la recherche
        logger.exception("Erreur du connecteur %s", cid)
        return [], ConnectorStatus(
            connector=cid,
            ok=False,
            message=f"{type(exc).__name__}: {exc}"[:500],
            duration_ms=elapsed(),
        )
    findings = list(findings or [])
    return findings, ConnectorStatus(
        connector=cid, ok=True, count=len(findings), duration_ms=elapsed()
    )


async def run_search(
    query: PersonQuery,
    purpose: Purpose,
    connector_ids: list[str] | None = None,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
) -> Report:
    settings = settings or get_settings()
    classes = select_connectors(connector_ids)
    timeout = settings.http_timeout + CONNECTOR_TIMEOUT_MARGIN

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(
            timeout=settings.http_timeout,
            headers={"User-Agent": settings.user_agent},
            follow_redirects=True,
        )
    try:
        results = await asyncio.gather(
            *(_run_one(cls, settings, client, query, timeout) for cls in classes.values())
        )
    finally:
        if own_client:
            await client.aclose()

    all_findings: list[Finding] = []
    statuses: list[ConnectorStatus] = []
    for findings, status in results:
        all_findings.extend(findings)
        statuses.append(status)

    created_at = datetime.now(UTC)
    return Report(
        id=uuid.uuid4().hex,
        query=query,
        purpose=purpose,
        created_at=created_at,
        expires_at=created_at + timedelta(days=settings.retention_days),
        findings=_resolve(all_findings, query),
        statuses=statuses,
    )
