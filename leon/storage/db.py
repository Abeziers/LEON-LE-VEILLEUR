"""Persistance SQLite des rapports, rétention limitée et journal d'audit (RGPD)."""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from leon.config import Settings
from leon.models import Report

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    purpose_basis TEXT NOT NULL,
    findings_count INTEGER NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_expires_at ON reports(expires_at);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    action TEXT NOT NULL,
    report_id TEXT,
    full_name TEXT,
    purpose_basis TEXT,
    purpose_note TEXT
);
"""


class AuditAction(StrEnum):
    SEARCH = "search"
    VIEW = "view"
    EXPORT = "export"
    DELETE = "delete"
    PURGE = "purge"


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    # Format UTC fixe -> comparaisons lexicographiques correctes en SQL
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


class Store:
    """Accès SQLite thread-safe (une connexion partagée protégée par un verrou)."""

    def __init__(self, path: str = "leon.db") -> None:
        self.path = path
        if path != ":memory:" and not path.startswith("file:"):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    @classmethod
    def from_settings(cls, settings: Settings) -> Store:
        return cls(settings.database_path)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- Rapports -----------------------------------------------------------
    def save(self, report: Report) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO reports "
                "(id, full_name, created_at, expires_at, purpose_basis, findings_count, data) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    report.id,
                    report.query.full_name,
                    _iso(report.created_at),
                    _iso(report.expires_at),
                    str(report.purpose.basis),
                    len(report.findings),
                    report.model_dump_json(),
                ),
            )
            self._conn.commit()

    def get(self, report_id: str) -> Report | None:
        """Retourne le rapport, ou None s'il n'existe pas ou a expiré."""
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM reports WHERE id = ? AND expires_at > ?",
                (report_id, _iso(datetime.now(UTC))),
            ).fetchone()
        return Report.model_validate_json(row["data"]) if row else None

    def list(self) -> list[dict[str, Any]]:
        """Résumés des rapports non expirés, plus récent d'abord."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, full_name, created_at, expires_at, purpose_basis, findings_count "
                "FROM reports WHERE expires_at > ? ORDER BY created_at DESC",
                (_iso(datetime.now(UTC)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete(self, report_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM reports WHERE id = ?", (report_id,))
            self._conn.commit()
        return cur.rowcount > 0

    def purge_expired(self, now: datetime | None = None) -> int:
        """Supprime les rapports dont la durée de conservation est dépassée."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM reports WHERE expires_at <= ?", (_iso(now or datetime.now(UTC)),)
            )
            self._conn.commit()
        return cur.rowcount

    # --- Journal d'audit (jamais de résultats) -----------------------------
    def audit(
        self,
        action: AuditAction | str,
        report_id: str | None = None,
        full_name: str | None = None,
        purpose_basis: str | None = None,
        purpose_note: str | None = None,
    ) -> None:
        action = AuditAction(action)
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log (at, action, report_id, full_name, purpose_basis, "
                "purpose_note) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    _iso(datetime.now(UTC)),
                    str(action),
                    report_id,
                    full_name,
                    str(purpose_basis) if purpose_basis is not None else None,
                    purpose_note,
                ),
            )
            self._conn.commit()

    def audit_report(self, action: AuditAction | str, report: Report) -> None:
        self.audit(
            action,
            report_id=report.id,
            full_name=report.query.full_name,
            purpose_basis=str(report.purpose.basis),
            purpose_note=report.purpose.note,
        )

    def list_audit(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Entrées du journal, plus récentes d'abord."""
        sql = (
            "SELECT id, at, action, report_id, full_name, purpose_basis, purpose_note "
            "FROM audit_log ORDER BY id DESC"
        )
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
