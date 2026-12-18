"""Interface commune des connecteurs de sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

import httpx

from leon.config import Settings
from leon.models import Finding, PersonQuery


class ConnectorSkipped(Exception):
    """Levée quand un connecteur ne peut pas tourner (ex. clé API absente)."""


class Connector(ABC):
    #: identifiant court, unique (ex. "brave")
    id: ClassVar[str]
    #: nom lisible (ex. "Brave Search")
    name: ClassVar[str]
    #: description courte affichée dans l'UI
    description: ClassVar[str] = ""
    #: variables d'env nécessaires (noms des attributs Settings), vide si aucune clé
    required_settings: ClassVar[tuple[str, ...]] = ()

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client

    def is_configured(self) -> bool:
        return all(getattr(self.settings, s, None) for s in self.required_settings)

    @abstractmethod
    async def search(self, query: PersonQuery) -> list[Finding]:
        """Retourne les éléments trouvés. Doit lever ConnectorSkipped si non configuré.

        Règles : uniquement des API officielles ou sources publiques autorisées ; ne jamais
        contourner authentification, paywall, CAPTCHA ou CGU ; pas de données issues de fuites.
        Chaque Finding DOIT porter un SourceRef complet (attribution).
        """


_REGISTRY: dict[str, type[Connector]] = {}


def register(cls: type[Connector]) -> type[Connector]:
    if cls.id in _REGISTRY:
        raise ValueError(f"Connecteur déjà enregistré : {cls.id}")
    _REGISTRY[cls.id] = cls
    return cls


def registry() -> dict[str, type[Connector]]:
    # Import des modules pour déclencher l'enregistrement
    from leon import connectors  # noqa: F401

    return dict(_REGISTRY)
