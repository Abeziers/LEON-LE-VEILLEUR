# Architecture de LEON le Veilleur

Stack : Python 3.11+, FastAPI, httpx (async), SQLite (stdlib `sqlite3`), UI statique (HTML/CSS/JS vanilla) servie par FastAPI.

```
leon/
  config.py              Settings (variables d'env LEON_*)
  models.py              Contrats partagés : PersonQuery, Purpose, Finding, SourceRef, Report, ConnectorStatus
  connectors/
    base.py              Connector (ABC), ConnectorSkipped, @register, registry()
    _all.py              importe tous les modules connecteurs (liste maintenue à l'intégration)
    <source>.py          un module par source
  resolution/__init__.py process(findings, query) -> list[Finding]   (dédup + score + tri)
  orchestrator.py        run_search(query, purpose, connector_ids=None) -> Report
  storage/db.py          persistance SQLite, rétention, suppression, journal d'audit
  api/app.py             FastAPI (API JSON + sert leon/web/static à "/")
  cli.py                 `leon serve`, `leon search`, `leon purge`
  web/static/            index.html, app.js, styles.css
tests/                   pytest ; tout appel HTTP est mocké (respx), aucun appel réseau réel
```

## Flux

1. L'utilisateur saisit prénom + nom (+ indices : entreprise, ville, mots-clés) **et une finalité** (base légale + justification). Sans finalité, la recherche est refusée.
2. `orchestrator.run_search` instancie tous les connecteurs configurés et les lance en parallèle (`asyncio.gather`, timeout par connecteur). Un connecteur non configuré lève `ConnectorSkipped` → statut `skipped`. Une erreur → statut `ok=False` avec message ; elle ne fait jamais échouer la recherche entière.
3. `resolution.process` normalise, déduplique (fusionne les doublons dans `also_seen_in`), calcule `relevance` (0..1) et trie.
4. Le `Report` est persisté avec `expires_at = created_at + retention_days`. Purge automatique au démarrage et à chaque recherche.

## Contrat de `leon.resolution`

```python
def process(findings: list[Finding], query: PersonQuery) -> list[Finding]
```
Retourne la liste dédupliquée, chaque Finding avec `relevance` rempli, triée par pertinence décroissante.

## Contrat de l'API HTTP

| Méthode | Chemin | Corps / réponse |
|---|---|---|
| GET | `/api/health` | `{"status":"ok","version":...}` |
| GET | `/api/connectors` | `[{id,name,description,configured,required_settings}]` |
| GET | `/api/legal` | `{retention_days, require_purpose, purposes:[{value,label}], notice}` (notice = texte RGPD en français) |
| POST | `/api/searches` | corps `{"query": PersonQuery, "purpose": Purpose, "connectors": [ids]? }` → `201` + `Report` (synchrone). `422` si finalité absente/invalide |
| GET | `/api/searches` | `[{id, full_name, created_at, expires_at, purpose_basis, findings_count}]` (plus récent d'abord) |
| GET | `/api/searches/{id}` | `Report` ou `404` |
| DELETE | `/api/searches/{id}` | `204` (droit à l'effacement) |
| GET | `/api/searches/{id}/export?format=json\|markdown` | fichier téléchargeable (Content-Disposition attachment) |
| GET | `/` | UI (leon/web/static/index.html), assets sous `/static/` |

Les objets sont sérialisés tels que définis dans `leon/models.py` (`model_dump(mode="json")`).

## Garde-fous (non négociables)

- Uniquement des API officielles et des sources publiques licites. Pas de contournement d'authentification, paywall, CAPTCHA ; pas de scraping interdit par les CGU ; aucune donnée issue de fuites ou bases piratées.
- Réseaux sociaux (LinkedIn, X, Instagram, Facebook...) : uniquement les métadonnées renvoyées par les API de moteurs de recherche (titre, extrait, URL publique). On n'accède jamais aux pages de profil.
- Chaque résultat porte une attribution de source (`SourceRef`) visible dans l'UI et les exports.
- Finalité obligatoire, rétention limitée, suppression à la demande, journal d'audit (qui/quand/finalité, sans les résultats).
