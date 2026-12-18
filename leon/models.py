"""Contrats de données partagés par tous les modules. NE PAS modifier sans coordination."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl, computed_field


class Category(StrEnum):
    WEB = "web"  # résultat de moteur de recherche généraliste
    NEWS = "news"  # article de presse
    SOCIAL = "social"  # profil réseau social / professionnel (LinkedIn, X, GitHub...)
    COMPANY = "company"  # mandat, entreprise, dirigeant (registres)
    LEGAL = "legal"  # annonces légales (BODACC...)
    ENCYCLOPEDIA = "encyclopedia"  # Wikipedia / Wikidata
    CODE = "code"  # dépôts, contributions open source


class PurposeBasis(StrEnum):
    """Base légale / finalité déclarée (RGPD art. 6)."""

    DUE_DILIGENCE = "due_diligence"  # vérification d'un partenaire / fournisseur
    RECRUITMENT = "recruitment"  # vérification de parcours d'un candidat
    JOURNALISM = "journalism"  # travail journalistique
    SELF_CHECK = "self_check"  # recherche sur soi-même (e-réputation)
    SECURITY = "security"  # prévention de fraude / sécurité
    OTHER = "other"


class PersonQuery(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    # Indices optionnels pour désambiguïser (homonymes)
    company: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default="FR", max_length=2)
    keywords: list[str] = Field(default_factory=list, max_length=10)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def full_name(self) -> str:
        return f"{self.first_name.strip()} {self.last_name.strip()}"


class Purpose(BaseModel):
    basis: PurposeBasis
    note: str = Field(
        min_length=10, max_length=1000, description="Justification de l'intérêt légitime"
    )


class SourceRef(BaseModel):
    """Attribution obligatoire : d'où vient l'information."""

    connector: str  # ex. "brave", "pappers"
    name: str  # nom lisible, ex. "Brave Search"
    url: HttpUrl | None = None  # URL de la page d'origine
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    license: str | None = None  # ex. "Licence Ouverte 2.0", "CC BY-SA 4.0"


class Finding(BaseModel):
    """Un élément d'information trouvé sur la personne."""

    category: Category
    title: str
    summary: str | None = None
    url: HttpUrl | None = None
    published_at: datetime | None = None
    source: SourceRef
    # Données structurées libres (ex. siren, fonction, réseau, handle...)
    attributes: dict[str, str | int | float | bool | None | list[str]] = Field(default_factory=dict)
    # Rempli par la résolution d'entité (0..1) : probabilité que ça concerne la bonne personne
    relevance: float | None = None
    # Rempli par la déduplication : autres sources confirmant le même élément
    also_seen_in: list[SourceRef] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def fingerprint(self) -> str:
        base = str(self.url) if self.url else f"{self.category}|{self.title.lower().strip()}"
        return hashlib.sha256(base.encode()).hexdigest()[:16]


class ConnectorStatus(BaseModel):
    connector: str
    ok: bool
    skipped: bool = False  # ex. clé API manquante
    message: str | None = None
    count: int = 0
    duration_ms: int = 0


class Report(BaseModel):
    id: str
    query: PersonQuery
    purpose: Purpose
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime
    findings: list[Finding] = Field(default_factory=list)
    statuses: list[ConnectorStatus] = Field(default_factory=list)
