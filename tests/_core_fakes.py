"""Faux connecteurs et utilitaires partagés par les tests orchestrateur / stockage / API / CLI."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from leon.config import Settings
from leon.connectors import base
from leon.models import (
    Category,
    ConnectorStatus,
    Finding,
    PersonQuery,
    Purpose,
    PurposeBasis,
    Report,
    SourceRef,
)


def make_settings(**kw) -> Settings:
    defaults = {
        "database_path": ":memory:",
        "retention_days": 30,
        "http_timeout": 2.0,
        "brave_api_key": None,
    }
    defaults.update(kw)
    return Settings(_env_file=None, **defaults)


def make_finding(title: str, connector: str = "fake_ok", **kw) -> Finding:
    return Finding(
        category=kw.pop("category", Category.WEB),
        title=title,
        url=kw.pop("url", f"https://example.org/{title.replace(' ', '-').lower()}"),
        source=SourceRef(
            connector=connector,
            name="Fake OK",
            url="https://example.org/",
            license="Licence Ouverte 2.0",
        ),
        **kw,
    )


class FakeOk(base.Connector):
    id = "fake_ok"
    name = "Fake OK"
    description = "Retourne deux résultats"

    async def search(self, query: PersonQuery) -> list[Finding]:
        return [make_finding(f"{query.full_name} profil"), make_finding("Article presse")]


class FakeSkipped(base.Connector):
    id = "fake_skipped"
    name = "Fake Skipped"
    required_settings = ("brave_api_key",)

    async def search(self, query: PersonQuery) -> list[Finding]:
        if not self.is_configured():
            raise base.ConnectorSkipped("Clé API manquante")
        return []


class FakeFailing(base.Connector):
    id = "fake_failing"
    name = "Fake Failing"

    async def search(self, query: PersonQuery) -> list[Finding]:
        raise RuntimeError("boom")


class FakeSlow(base.Connector):
    id = "fake_slow"
    name = "Fake Slow"

    async def search(self, query: PersonQuery) -> list[Finding]:
        await asyncio.sleep(10)
        return [make_finding("trop tard")]


class FakeHttp(base.Connector):
    id = "fake_http"
    name = "Fake HTTP"

    async def search(self, query: PersonQuery) -> list[Finding]:
        r = await self.client.get("https://api.example.test/search", params={"q": query.full_name})
        r.raise_for_status()
        return [
            make_finding(item["title"], connector=self.id, url=item["url"])
            for item in r.json()["items"]
        ]


FAKES = {c.id: c for c in (FakeOk, FakeSkipped, FakeFailing, FakeSlow, FakeHttp)}


def fake_process(findings: list[Finding], query: PersonQuery) -> list[Finding]:
    """Remplaçant déterministe de leon.resolution.process."""
    out = [f.model_copy(update={"relevance": 0.5 + 0.1 * i}) for i, f in enumerate(findings)]
    return sorted(out, key=lambda f: f.relevance or 0, reverse=True)


def install_fakes(monkeypatch: pytest.MonkeyPatch, fakes: dict | None = None) -> None:
    import leon.resolution

    chosen = dict(FAKES if fakes is None else fakes)
    monkeypatch.setattr(base, "registry", lambda: dict(chosen))
    monkeypatch.setattr(leon.resolution, "process", fake_process, raising=False)


def make_query(**kw) -> PersonQuery:
    return PersonQuery(first_name="Jeanne", last_name="Dupont", **kw)


def make_purpose() -> Purpose:
    return Purpose(basis=PurposeBasis.DUE_DILIGENCE, note="Vérification d'un futur fournisseur")


def make_report(
    report_id: str = "r1", *, created_at: datetime | None = None, days: int = 30, findings=None
) -> Report:
    created = created_at or datetime.now(UTC)
    return Report(
        id=report_id,
        query=make_query(company="ACME", city="Lyon"),
        purpose=make_purpose(),
        created_at=created,
        expires_at=created + timedelta(days=days),
        findings=findings
        if findings is not None
        else [
            make_finding("Profil | pro", relevance=0.87, category=Category.SOCIAL),
            make_finding(
                "Mandat ACME",
                category=Category.COMPANY,
                relevance=0.6,
                attributes={"siren": "123456789", "fonction": "Présidente"},
                also_seen_in=[SourceRef(connector="pappers", name="Pappers")],
            ),
        ],
        statuses=[
            ConnectorStatus(connector="fake_ok", ok=True, count=2, duration_ms=12),
            ConnectorStatus(connector="brave", ok=False, skipped=True, message="Clé absente"),
        ],
    )
