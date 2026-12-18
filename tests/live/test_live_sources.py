"""Tests d'intégration contre les vraies sources publiques.

Exclus par défaut (`-m 'not live'`). Lancer avec : pytest -m live
Les connecteurs à clé sont ignorés si la variable LEON_* correspondante est absente.
La personne recherchée est une personnalité publique (dirigeant d'entreprise connu).
"""

import httpx
import pytest

from leon.config import Settings
from leon.connectors.base import ConnectorSkipped, registry
from leon.models import PersonQuery

pytestmark = pytest.mark.live

QUERY = PersonQuery(first_name="Xavier", last_name="Niel", company="Iliad")

# Sources dont on attend au moins un résultat pour cette personne
EXPECT_RESULTS = {"brave", "wikipedia", "wikidata", "recherche_entreprises", "social_profiles"}


@pytest.mark.parametrize("connector_id", sorted(registry()))
async def test_connector_live(connector_id: str) -> None:
    settings = Settings()
    cls = registry()[connector_id]
    async with httpx.AsyncClient(
        timeout=settings.http_timeout,
        headers={"User-Agent": settings.user_agent},
        follow_redirects=True,
    ) as client:
        connector = cls(settings, client)
        try:
            findings = await connector.search(QUERY)
        except ConnectorSkipped as exc:
            pytest.skip(f"{connector_id} non configuré : {exc}")
    print(f"{connector_id}: {len(findings)} résultat(s)")
    for f in findings:
        assert f.source.connector == connector_id
        assert f.title
    if connector_id in EXPECT_RESULTS:
        assert findings, f"{connector_id} n'a rien renvoyé"
