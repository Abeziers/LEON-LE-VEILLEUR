import json

import pytest

from leon import cli
from leon.storage.db import Store
from tests._core_fakes import install_fakes, make_settings


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    path = str(tmp_path / "cli.db")
    monkeypatch.setattr(cli, "get_settings", lambda: make_settings(database_path=path))
    return path


ARGS = [
    "search",
    "Jeanne",
    "Dupont",
    "--purpose",
    "self_check",
    "--note",
    "Vérification de ma propre e-réputation",
]


def test_search_markdown(db_path, capsys):
    assert cli.main([*ARGS, "--company", "ACME", "--connectors", "fake_ok,fake_failing"]) == 0
    out = capsys.readouterr().out
    assert "# Rapport LEON le Veilleur — Jeanne Dupont" in out
    assert "| fake_failing | erreur |" in out
    s = Store(db_path)
    assert len(s.list()) == 1
    assert s.list_audit()[0]["action"] == "search"
    s.close()


def test_search_json(db_path, capsys):
    assert cli.main([*ARGS, "--format", "json", "--city", "Lyon", "--connectors", "fake_ok"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["query"]["city"] == "Lyon"
    assert data["purpose"]["basis"] == "self_check"


def test_search_requires_purpose(db_path):
    with pytest.raises(SystemExit):
        cli.main(["search", "Jeanne", "Dupont", "--note", "Une note suffisamment longue"])


def test_search_short_note_and_unknown_connector(db_path, capsys):
    assert cli.main(["search", "J", "D", "--purpose", "other", "--note", "court"]) == 2
    assert cli.main([*ARGS, "--connectors", "nope"]) == 2
    assert "nope" in capsys.readouterr().err


def test_purge(db_path, capsys):
    assert cli.main(["purge"]) == 0
    assert "0 rapport(s)" in capsys.readouterr().out


def test_connectors(db_path, capsys):
    assert cli.main(["connectors"]) == 0
    out = capsys.readouterr().out
    assert "fake_ok" in out and "configuré" in out
    assert "fake_skipped" in out and "non configuré (LEON_BRAVE_API_KEY)" in out


def test_serve_invokes_uvicorn(monkeypatch):
    calls = {}
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.update(app=app, **kw))
    assert cli.main(["serve", "--port", "9000"]) == 0
    assert calls == {"app": "leon.api.app:app", "host": "127.0.0.1", "port": 9000}
