import httpx
import pytest
import respx

from leon import orchestrator
from leon.orchestrator import run_search
from tests._core_fakes import install_fakes, make_purpose, make_query, make_settings


@pytest.fixture(autouse=True)
def _fakes(monkeypatch):
    install_fakes(monkeypatch)


def _by_id(report):
    return {s.connector: s for s in report.statuses}


async def test_mixed_connectors_never_fail_search(monkeypatch):
    monkeypatch.setattr(orchestrator, "CONNECTOR_TIMEOUT_MARGIN", 0.0)
    settings = make_settings(http_timeout=0.2, retention_days=7)
    async with httpx.AsyncClient() as client:
        report = await run_search(
            make_query(),
            make_purpose(),
            ["fake_ok", "fake_skipped", "fake_failing", "fake_slow"],
            settings=settings,
            client=client,
        )
        assert not client.is_closed  # un client fourni n'est pas fermé par l'orchestrateur
    st = _by_id(report)
    assert st["fake_ok"].ok and st["fake_ok"].count == 2
    assert st["fake_skipped"].skipped and not st["fake_skipped"].ok
    assert st["fake_skipped"].message == "Clé API manquante"
    assert not st["fake_failing"].ok and "boom" in st["fake_failing"].message
    assert not st["fake_slow"].ok and "Délai" in st["fake_slow"].message
    assert st["fake_slow"].duration_ms < 2000
    assert len(report.findings) == 2
    assert all(f.relevance is not None for f in report.findings)
    assert len(report.id) == 32
    assert (report.expires_at - report.created_at).days == 7


async def test_unknown_connector_raises():
    with pytest.raises(ValueError, match="nope"):
        await run_search(
            make_query(), make_purpose(), ["fake_ok", "nope"], settings=make_settings()
        )


async def test_statuses_follow_requested_order():
    report = await run_search(
        make_query(), make_purpose(), ["fake_ok", "fake_skipped"], settings=make_settings()
    )
    assert [s.connector for s in report.statuses] == ["fake_ok", "fake_skipped"]


@respx.mock
async def test_shared_client_built_from_settings(monkeypatch):
    route = respx.get("https://api.example.test/search").mock(
        return_value=httpx.Response(
            200, json={"items": [{"title": "Jeanne Dupont", "url": "https://example.org/jd"}]}
        )
    )
    settings = make_settings(user_agent="LeonTest/1.0")
    report = await run_search(make_query(), make_purpose(), ["fake_http"], settings=settings)
    assert route.called
    req = route.calls.last.request
    assert req.headers["User-Agent"] == "LeonTest/1.0"
    assert req.url.params["q"] == "Jeanne Dupont"
    assert report.statuses[0].ok and report.statuses[0].count == 1
    assert report.findings[0].source.connector == "fake_http"


@respx.mock
async def test_http_error_is_isolated():
    respx.get("https://api.example.test/search").mock(return_value=httpx.Response(500))
    report = await run_search(
        make_query(), make_purpose(), ["fake_http", "fake_ok"], settings=make_settings()
    )
    st = _by_id(report)
    assert not st["fake_http"].ok and "HTTPStatusError" in st["fake_http"].message
    assert st["fake_ok"].ok


async def test_default_runs_every_registered_connector(monkeypatch):
    monkeypatch.setattr(orchestrator, "CONNECTOR_TIMEOUT_MARGIN", 0.0)
    report = await run_search(
        make_query(), make_purpose(), settings=make_settings(http_timeout=0.1)
    )
    assert {s.connector for s in report.statuses} == {
        "fake_ok",
        "fake_skipped",
        "fake_failing",
        "fake_slow",
        "fake_http",
    }
