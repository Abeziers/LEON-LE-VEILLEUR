from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from leon.api.app import create_app
from leon.storage.db import Store
from tests._core_fakes import install_fakes, make_report, make_settings

PURPOSE = {"basis": "recruitment", "note": "Vérification du parcours d'un candidat"}
QUERY = {"first_name": "Jeanne", "last_name": "Dupont", "company": "ACME"}


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


@pytest.fixture
def client(monkeypatch, store):
    install_fakes(monkeypatch)
    app = create_app(settings=make_settings(retention_days=10), store=store)
    with TestClient(app) as c:
        yield c


def _search(client, **extra):
    body = {"query": QUERY, "purpose": PURPOSE, "connectors": ["fake_ok", "fake_skipped"]}
    body.update(extra)
    return client.post("/api/searches", json=body)


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_connectors(client):
    data = {c["id"]: c for c in client.get("/api/connectors").json()}
    assert data["fake_ok"]["configured"] is True
    assert data["fake_skipped"]["configured"] is False
    assert data["fake_skipped"]["required_settings"] == ["brave_api_key"]
    assert set(data["fake_ok"]) == {"id", "name", "description", "configured", "required_settings"}


def test_legal(client):
    data = client.get("/api/legal").json()
    assert data["retention_days"] == 10 and data["require_purpose"] is True
    values = {p["value"] for p in data["purposes"]}
    assert values == {
        "due_diligence",
        "recruitment",
        "journalism",
        "self_check",
        "security",
        "other",
    }
    assert all(p["label"] for p in data["purposes"])
    for word in ("RGPD", "10 jours", "CNIL", "DELETE", "responsable de traitement", "Minimisation"):
        assert word in data["notice"]


def test_search_requires_purpose(client, store):
    r = client.post("/api/searches", json={"query": QUERY})
    assert r.status_code == 422
    assert store.list_audit() == []


@pytest.mark.parametrize(
    "purpose",
    [
        {"basis": "spying", "note": "Une note suffisamment longue"},
        {"basis": "other", "note": "court"},
    ],
)
def test_search_invalid_purpose(client, purpose):
    assert _search(client, purpose=purpose).status_code == 422


def test_search_unknown_connector(client):
    assert _search(client, connectors=["nope"]).status_code == 422


def test_purpose_optional_when_disabled(monkeypatch, store):
    install_fakes(monkeypatch)
    app = create_app(settings=make_settings(require_purpose=False), store=store)
    with TestClient(app) as c:
        r = c.post("/api/searches", json={"query": QUERY, "connectors": ["fake_ok"]})
    assert r.status_code == 201
    assert r.json()["purpose"]["basis"] == "other"


def test_crud_flow_and_audit(client, store):
    r = _search(client)
    assert r.status_code == 201
    report = r.json()
    rid = report["id"]
    assert report["purpose"]["basis"] == "recruitment"
    assert len(report["findings"]) == 2
    assert {s["connector"] for s in report["statuses"]} == {"fake_ok", "fake_skipped"}
    created = datetime.fromisoformat(report["created_at"])
    assert datetime.fromisoformat(report["expires_at"]) - created == timedelta(days=10)

    listing = client.get("/api/searches").json()
    assert listing[0]["id"] == rid and listing[0]["findings_count"] == 2
    assert listing[0]["full_name"] == "Jeanne Dupont"

    assert client.get(f"/api/searches/{rid}").json()["id"] == rid
    assert client.get("/api/searches/missing").status_code == 404

    assert client.delete(f"/api/searches/{rid}").status_code == 204
    assert client.get(f"/api/searches/{rid}").status_code == 404
    assert client.delete(f"/api/searches/{rid}").status_code == 404
    assert client.get("/api/searches").json() == []

    actions = [e["action"] for e in store.list_audit()][::-1]
    assert actions == ["search", "view", "delete"]
    assert all(e["report_id"] == rid for e in store.list_audit())
    assert "Article presse" not in str(store.list_audit())


def test_export_formats(client, store):
    rid = _search(client).json()["id"]
    r = client.get(f"/api/searches/{rid}/export?format=json")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["content-disposition"] == f'attachment; filename="leon-rapport-{rid}.json"'
    assert r.json()["id"] == rid

    r = client.get(f"/api/searches/{rid}/export?format=markdown")
    assert r.headers["content-type"].startswith("text/markdown")
    assert r.headers["content-disposition"].endswith(f'leon-rapport-{rid}.md"')
    assert "# Rapport LEON le Veilleur" in r.text

    assert client.get(f"/api/searches/{rid}/export?format=pdf").status_code == 422
    assert client.get("/api/searches/nope/export").status_code == 404
    assert [e["action"] for e in store.list_audit()][:2] == ["export", "export"]


def test_purge_on_startup_and_search(monkeypatch, store):
    install_fakes(monkeypatch)
    old = datetime.now(UTC) - timedelta(days=60)
    store.save(make_report("expired1", created_at=old))
    app = create_app(settings=make_settings(), store=store)
    with TestClient(app) as c:
        assert store.list_audit()[0]["action"] == "purge"
        store.save(make_report("expired2", created_at=old))
        assert _search(c).status_code == 201
        ids = [i["id"] for i in c.get("/api/searches").json()]
    assert "expired1" not in ids and "expired2" not in ids
    assert [e["action"] for e in store.list_audit()][:2] == ["search", "purge"]


def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert client.get("/static/does-not-exist.js").status_code == 404


def test_module_level_app_is_lazy():
    import leon.api.app as mod

    assert mod.app.title == "LEON le Veilleur"
