# Contribuer à LEON le Veilleur

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check . && pytest -q
```

La CI (Python 3.11 à 3.13) exécute exactement ces deux commandes : elles doivent passer.

## Ajouter un connecteur (nouvelle source)

1. **Créer `leon/connectors/<source>.py`** en sous-classant `Connector` et en le décorant
   avec `@register` :

   ```python
   from leon.connectors.base import Connector, ConnectorSkipped, register
   from leon.models import Category, Finding, PersonQuery, SourceRef


   @register
   class MaSource(Connector):
       id = "ma_source"                      # identifiant court et unique
       name = "Ma Source"
       description = "Ce que la source apporte."
       required_settings = ("ma_source_api_key",)   # () si aucune clé

       async def search(self, query: PersonQuery) -> list[Finding]:
           if not self.is_configured():
               raise ConnectorSkipped("LEON_MA_SOURCE_API_KEY manquante")
           resp = await self.client.get(
               "https://api.exemple.org/search",
               params={"q": query.full_name},
               headers={"Authorization": f"Bearer {self.settings.ma_source_api_key}"},
               timeout=self.settings.http_timeout,
           )
           resp.raise_for_status()
           return [
               Finding(
                   category=Category.WEB,
                   title=item["title"],
                   url=item["url"],
                   source=SourceRef(connector=self.id, name=self.name, url=item["url"]),
               )
               for item in resp.json()["results"][: self.settings.max_results_per_connector]
           ]
   ```

   Utilisez toujours `self.client` (le client `httpx.AsyncClient` partagé, qui porte le
   User-Agent) : jamais de client créé à la main.

2. **L'enregistrer dans `leon/connectors/_all.py`** (ajouter l'import du module), sinon il
   ne sera jamais chargé.

3. **Clé éventuelle** : ajouter le champ dans `leon/config.py` (préfixe `LEON_` automatique),
   le documenter dans `.env.example` (lien d'inscription, offre gratuite) et dans le tableau
   des sources du `README.md`.

4. **Tests** dans `tests/connectors/test_<source>.py`, avec
   [respx](https://lundberg.github.io/respx/) : **aucun appel réseau réel**. Couvrir au
   minimum : cas nominal (réponse fixe → `Finding` attendus avec `SourceRef` complet),
   `ConnectorSkipped` sans clé, réponse vide, erreur HTTP.

## Règles de sourçage (non négociables)

- Uniquement des **API officielles** ou des sources publiques dont les CGU autorisent l'usage
  automatisé. Respecter les quotas et limites de débit.
- Jamais de contournement d'authentification, de paywall, de CAPTCHA ou de blocage ;
  pas de scraping interdit par les CGU.
- **Réseaux sociaux** (LinkedIn, X, Instagram, Facebook…) : uniquement les métadonnées
  renvoyées par les API de moteurs de recherche (titre, extrait, URL) ; ne jamais ouvrir les
  pages de profil.
- **Aucune donnée issue de fuites**, de bases piratées ou de courtiers en données.
- Pas de collecte ciblée de données sensibles (art. 9 RGPD).
- Chaque `Finding` porte un **`SourceRef` complet** : connecteur, nom, URL d'origine,
  licence si connue (ex. « Licence Ouverte 2.0 », « CC BY-SA 4.0 »).
- Une erreur ne doit jamais faire échouer la recherche entière : levez une exception, c'est
  l'orchestrateur qui la convertit en statut d'erreur.

Voir aussi [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) et [docs/RGPD.md](docs/RGPD.md).
