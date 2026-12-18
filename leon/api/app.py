"""API HTTP de LEON le Veilleur (FastAPI) + service de l'UI statique."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from leon import __version__
from leon.config import Settings, get_settings
from leon.connectors import base
from leon.exporters import PURPOSE_LABELS, to_json, to_markdown
from leon.models import PersonQuery, Purpose, PurposeBasis, Report
from leon.orchestrator import connector_info, run_search, select_connectors
from leon.storage.db import AuditAction, Store

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"


class SearchRequest(BaseModel):
    query: PersonQuery
    purpose: Purpose | None = None
    connectors: list[str] | None = Field(default=None, max_length=50)


class ReportSummary(BaseModel):
    id: str
    full_name: str
    created_at: str
    expires_at: str
    purpose_basis: str
    findings_count: int


def legal_notice(settings: Settings) -> str:
    return (
        "LEON le Veilleur est un outil de recherche en sources ouvertes (OSINT) éthique. "
        "Toute recherche sur une personne physique constitue un traitement de données "
        "personnelles soumis au Règlement général sur la protection des données (RGPD) et à "
        "la loi Informatique et Libertés.\n\n"
        "Responsabilité : en lançant une recherche, vous agissez en tant que responsable de "
        "traitement. Vous devez disposer d'une base légale (RGPD art. 6, le plus souvent "
        "l'intérêt légitime) et informer, lorsque c'est requis, la personne concernée "
        "(art. 14).\n\n"
        "Limitation des finalités : chaque recherche exige une finalité déclarée et justifiée. "
        "Les informations obtenues ne doivent pas être réutilisées pour une autre finalité, "
        "ni servir à du profilage, de la surveillance ou du harcèlement.\n\n"
        "Minimisation : seules les informations utiles à la finalité doivent être conservées "
        "et exploitées. Ne recherchez pas de données sensibles (santé, opinions, religion, "
        "orientation sexuelle, etc., art. 9).\n\n"
        "Sources publiques uniquement : LEON n'interroge que des API officielles et des "
        "sources publiques licites. Aucun contournement d'authentification, de paywall ou de "
        "CAPTCHA, aucun scraping interdit par les CGU, aucune donnée issue de fuites. Pour les "
        "réseaux sociaux, seules les métadonnées publiques renvoyées par les moteurs de "
        "recherche sont affichées. Chaque résultat indique sa source.\n\n"
        f"Durée de conservation : les rapports sont conservés {settings.retention_days} jours "
        "puis supprimés automatiquement.\n\n"
        "Droit à l'effacement : un rapport peut être supprimé à tout moment (bouton "
        "« Supprimer » ou requête DELETE /api/searches/{id}). Les personnes concernées "
        "disposent de droits d'accès, de rectification, d'opposition et d'effacement.\n\n"
        "Journal d'audit : chaque recherche, consultation, export et suppression est "
        "journalisé (date, personne recherchée, finalité), sans les résultats.\n\n"
        "Informations : Commission nationale de l'informatique et des libertés (CNIL), "
        "https://www.cnil.fr — en cas de doute, consultez votre délégué à la protection des "
        "données (DPO)."
    )


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    """Construit l'application. Les réglages et la base sont résolus paresseusement."""
    state: dict[str, Any] = {"settings": settings, "store": store}

    def get_cfg() -> Settings:
        if state["settings"] is None:
            state["settings"] = get_settings()
        return state["settings"]

    def get_store() -> Store:
        if state["store"] is None:
            state["store"] = Store.from_settings(get_cfg())
        return state["store"]

    def purge() -> int:
        db = get_store()
        n = db.purge_expired()
        if n:
            db.audit(AuditAction.PURGE, purpose_note=f"{n} rapport(s) expiré(s) supprimé(s)")
        return n

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            purge()
        except Exception:  # pragma: no cover - ne bloque pas le démarrage
            logger.exception("Échec de la purge au démarrage")
        yield

    app = FastAPI(
        title="LEON le Veilleur",
        version=__version__,
        description="Recherche OSINT éthique sur une personne à partir de sources publiques.",
        lifespan=lifespan,
    )
    app.state.get_settings = get_cfg
    app.state.get_store = get_store

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/connectors")
    def connectors() -> list[dict[str, Any]]:
        cfg = get_cfg()
        return [connector_info(cls, cfg) for cls in base.registry().values()]

    @app.get("/api/legal")
    def legal() -> dict[str, Any]:
        cfg = get_cfg()
        return {
            "retention_days": cfg.retention_days,
            "require_purpose": cfg.require_purpose,
            "purposes": [
                {"value": p.value, "label": PURPOSE_LABELS.get(p.value, p.value)}
                for p in PurposeBasis
            ],
            "notice": legal_notice(cfg),
        }

    @app.post("/api/searches", status_code=201)
    async def create_search(body: SearchRequest) -> dict[str, Any]:
        cfg = get_cfg()
        purpose = body.purpose
        if purpose is None:
            if cfg.require_purpose:
                raise HTTPException(
                    status_code=422,
                    detail="Finalité obligatoire : indiquez une base légale et une "
                    "justification (RGPD).",
                )
            purpose = Purpose(
                basis=PurposeBasis.OTHER, note="Finalité non déclarée (contrôle désactivé)"
            )
        try:
            select_connectors(body.connectors)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        db = get_store()
        purge()
        report = await run_search(body.query, purpose, body.connectors, settings=cfg)
        db.save(report)
        db.audit_report(AuditAction.SEARCH, report)
        return report.model_dump(mode="json")

    @app.get("/api/searches", response_model=list[ReportSummary])
    def list_searches() -> list[dict[str, Any]]:
        return get_store().list()

    def _load(report_id: str) -> Report:
        report = get_store().get(report_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Rapport introuvable ou expiré")
        return report

    @app.get("/api/searches/{report_id}")
    def get_search(report_id: str) -> dict[str, Any]:
        report = _load(report_id)
        get_store().audit_report(AuditAction.VIEW, report)
        return report.model_dump(mode="json")

    @app.delete("/api/searches/{report_id}", status_code=204)
    def delete_search(report_id: str) -> Response:
        db = get_store()
        report = db.get(report_id)
        if not db.delete(report_id):
            raise HTTPException(status_code=404, detail="Rapport introuvable")
        if report is not None:
            db.audit_report(AuditAction.DELETE, report)
        else:
            db.audit(AuditAction.DELETE, report_id=report_id)
        return Response(status_code=204)

    @app.get("/api/searches/{report_id}/export")
    def export_search(
        report_id: str,
        format: Literal["json", "markdown", "md"] = Query("json"),  # noqa: A002
    ) -> Response:
        report = _load(report_id)
        get_store().audit_report(AuditAction.EXPORT, report)
        if format == "json":
            content, media, ext = to_json(report), "application/json", "json"
        else:
            content, media, ext = to_markdown(report), "text/markdown; charset=utf-8", "md"
        return Response(
            content=content,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="leon-rapport-{report.id}.{ext}"'
            },
        )

    @app.get("/", include_in_schema=False)
    def index() -> Response:
        page = STATIC_DIR / "index.html"
        if page.is_file():
            return FileResponse(page, media_type="text/html")
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'><title>LEON le Veilleur</title>"
            "<h1>LEON le Veilleur</h1><p>Interface non disponible. API : <a href='/docs'>"
            "/docs</a></p>"
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static")

    return app


app = create_app()
