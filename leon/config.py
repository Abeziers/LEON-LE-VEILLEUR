"""Configuration centralisée, lue depuis les variables d'environnement (préfixe LEON_) ou .env."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LEON_", env_file=".env", extra="ignore")

    # --- Moteurs de recherche ---
    brave_api_key: str | None = None
    google_cse_api_key: str | None = None
    google_cse_cx: str | None = None
    # --- Actualités ---
    gnews_api_key: str | None = None
    newsapi_key: str | None = None
    # --- Registres d'entreprises ---
    pappers_api_key: str | None = None
    insee_api_key: str | None = None  # clé API Sirene (portail-api.insee.fr)
    opencorporates_api_token: str | None = None
    # --- Réseaux / code ---
    github_token: str | None = None  # optionnel, augmente le quota

    # --- Fonctionnement ---
    http_timeout: float = 15.0
    user_agent: str = "LEON-le-Veilleur/0.1 (outil OSINT ethique; https://github.com/Abeziers/LEON-LE-VEILLEUR)"
    max_results_per_connector: int = 20
    database_path: str = "leon.db"
    retention_days: int = 30  # RGPD : purge automatique des recherches au-delà
    require_purpose: bool = True  # RGPD : finalité obligatoire pour lancer une recherche

    @field_validator("*", mode="before")
    @classmethod
    def _strip_strings(cls, v: object) -> object:
        # Tolère les espaces, retours à la ligne et guillemets collés par erreur autour des clés
        if isinstance(v, str):
            v = v.strip().strip("\"'").strip()
            return v
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
