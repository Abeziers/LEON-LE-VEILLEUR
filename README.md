# LEON le Veilleur

**LEON le Veilleur** est un outil de recherche OSINT **éthique** sur une personne. À partir d'un
prénom et d'un nom (et d'indices facultatifs : entreprise, ville, mots-clés), il interroge en
parallèle des **sources publiques et des API officielles** (moteurs de recherche, presse,
registres d'entreprises, annonces légales, encyclopédies, GitHub), déduplique les résultats,
estime leur pertinence (gestion des homonymes) et produit un rapport sourcé, exportable en JSON
ou Markdown.

> LEON n'est **pas** un outil de surveillance ni de traçage. Il est conçu pour des usages
> légitimes et proportionnés : vérification d'un partenaire commercial ou d'un fournisseur
> (due diligence), vérification de parcours d'un candidat dans les limites du droit du
> travail, travail journalistique, contrôle de sa propre e-réputation, prévention de la fraude.

## Cadre éthique et légal

Rechercher des informations sur une personne est un **traitement de données personnelles** au
sens du RGPD : **vous en êtes le responsable de traitement**. LEON vous aide à respecter vos
obligations, sans s'y substituer :

- **Finalité obligatoire** : aucune recherche sans base légale déclarée et justification écrite.
- **Minimisation** : uniquement des sources publiques et licites ; pas de données sensibles
  recherchées, pas de données issues de fuites ou de bases piratées.
- **Rétention limitée** : les recherches sont purgées automatiquement (30 jours par défaut).
- **Droit à l'effacement** : suppression d'une recherche à tout moment (UI, API, CLI).
- **Journal d'audit** : qui, quand, quelle finalité (sans stocker les résultats).
- **Attribution** : chaque résultat indique sa source, son URL et sa licence éventuelle.

Lisez **[docs/RGPD.md](docs/RGPD.md)** avant toute utilisation professionnelle.

## Fonctionnalités

- Recherche multi-sources asynchrone, avec délai maximal par source ; une source en échec ne
  bloque jamais la recherche.
- Sources sans clé actives d'office ; sources à clé activées dès que la clé est renseignée.
- Résolution d'entité : déduplication (« vu aussi dans… »), score de pertinence 0–1, tri.
- Interface web (HTML/CSS/JS sans framework) servie par FastAPI, API JSON documentée
  (`/docs`), et ligne de commande.
- Historique des recherches, export JSON / Markdown, suppression, purge.
- Stockage local SQLite : aucune donnée ne quitte votre machine hors des requêtes aux sources.

## Démarrage rapide

Prérequis : Python 3.11 ou plus récent.

```bash
git clone <url-du-depot> leon-le-veilleur
cd leon-le-veilleur
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env               # puis renseignez les clés que vous possédez
leon serve
```

Ouvrez ensuite <http://localhost:8000>. Sans aucune clé, LEON fonctionne déjà avec les sources
ouvertes (API Recherche d'entreprises, BODACC, Wikipedia, Wikidata, Google News RSS, GitHub).

## Docker

```bash
docker build -t leon-le-veilleur .
docker run --rm -p 8000:8000 \
  --env-file .env \
  -v leon-data:/data \
  leon-le-veilleur
```

L'image tourne avec un utilisateur non privilégié ; la base SQLite est stockée dans le volume
`/data` (`LEON_DATABASE_PATH=/data/leon.db`), ce qui conserve l'historique et le journal
d'audit entre deux redémarrages (ne redéfinissez pas `LEON_DATABASE_PATH` dans `.env`). La purge
de rétention s'applique comme en local.

## Ligne de commande

```bash
leon --help

# Lancer le serveur web
leon serve --host 127.0.0.1 --port 8000

# Recherche en ligne de commande (la finalité est obligatoire)
leon search "Marie" "Dupont" --company "Exemple SAS" --city Lyon \
  --purpose due_diligence --note "Vérification d'un futur fournisseur avant signature"

# Limiter à certaines sources, sortie JSON
leon search "Marie" "Dupont" --purpose self_check --note "Contrôle de ma propre e-réputation" \
  --connectors wikipedia,github --format json

# Lister les connecteurs et leur état de configuration
leon connectors

# Purger les recherches expirées
leon purge
```

Les options exactes sont listées par `leon search --help`. Finalités possibles :
`due_diligence`, `recruitment`, `journalism`, `self_check`, `security`, `other`.

## Sources

| Source | Catégorie | Clé requise | Lien d'inscription | Gratuit ? |
|---|---|---|---|---|
| API Recherche d'entreprises | Entreprises (dirigeants) | Non | — (<https://recherche-entreprises.api.gouv.fr/docs/>) | Oui (≈ 7 req/s) |
| BODACC | Annonces légales | Non | — (open data DILA) | Oui |
| Wikipedia | Encyclopédie | Non | — | Oui (CC BY-SA) |
| Wikidata | Encyclopédie | Non | — | Oui (CC0) |
| Google News (RSS) | Presse | Non | — | Oui |
| GitHub | Code / profils | Optionnelle (`LEON_GITHUB_TOKEN`) | <https://github.com/settings/personal-access-tokens/new> | Oui (60 req/h sans jeton, 5 000 req/h avec) |
| Brave Search | Web / réseaux (via résultats) | `LEON_BRAVE_API_KEY` | <https://api-dashboard.search.brave.com/> | 5 $ de crédits/mois, puis payant |
| Google Programmable Search | Web / réseaux (via résultats) | `LEON_GOOGLE_CSE_API_KEY` + `LEON_GOOGLE_CSE_CX` | <https://programmablesearchengine.google.com/controlpanel/all> | 100 req/jour — **fermée aux nouveaux clients, arrêt le 1er janvier 2027** |
| GNews | Presse | `LEON_GNEWS_API_KEY` | <https://gnews.io/register> | 100 req/jour, usage non commercial |
| NewsAPI.org | Presse | `LEON_NEWSAPI_KEY` | <https://newsapi.org/register> | 100 req/jour, développement uniquement |
| Pappers | Entreprises (mandats) | `LEON_PAPPERS_API_KEY` | <https://moncompte.pappers.fr/inscription> | 100 crédits offerts, puis payant |
| INSEE Sirene | Entreprises | `LEON_INSEE_API_KEY` | <https://portail-api.insee.fr/> | Oui (30 req/min) |
| OpenCorporates | Entreprises (international) | `LEON_OPENCORPORATES_API_TOKEN` | <https://opencorporates.com/pricing/> | Payant ; gratuit sur demande pour projets d'intérêt public |

Conditions vérifiées en décembre 2026 ; elles évoluent, consultez la page de chaque fournisseur.
Le détail de chaque variable est commenté dans [`.env.example`](.env.example). La liste des
connecteurs effectivement disponibles et configurés est exposée par `GET /api/connectors`.

## Architecture

```
leon/
  config.py         paramètres (variables d'environnement LEON_*)
  models.py         contrats partagés (PersonQuery, Purpose, Finding, Report…)
  connectors/       un module par source, enregistré via @register
  resolution/       déduplication, score de pertinence, tri
  orchestrator.py   exécution parallèle des connecteurs → Report
  storage/db.py     SQLite : rapports, rétention, suppression, journal d'audit
  api/app.py        API FastAPI + interface web statique
  cli.py            commandes leon serve / search / connectors / purge
```

Détails (flux, contrats, API HTTP, garde-fous) : **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.
Pour ajouter une source : **[CONTRIBUTING.md](CONTRIBUTING.md)**.

## Tests

```bash
ruff check .
pytest -q
```

Tous les appels HTTP sont simulés avec [respx](https://lundberg.github.io/respx/) : la suite de
tests ne fait **aucun** appel réseau réel et ne nécessite aucune clé. La CI GitHub Actions
exécute lint et tests sous Python 3.11, 3.12 et 3.13.

## Limites

- **Réseaux sociaux** (LinkedIn, X/Twitter, Instagram, Facebook, TikTok…) : LEON n'affiche que
  les métadonnées publiques renvoyées par les API de moteurs de recherche (titre, extrait,
  URL). Il n'ouvre jamais les pages de profil, ne se connecte à aucun compte et ne fait
  **aucun scraping**. Pour ces plateformes, la couverture dépend donc entièrement des moteurs
  de recherche configurés (Brave, Google).
- **Aucune donnée de fuite** : pas de bases piratées, pas de « breach data », pas de
  contournement d'authentification, de paywall ou de CAPTCHA.
- **Homonymes** : le score de pertinence est une estimation ; vérifiez toujours manuellement
  avant de tirer une conclusion sur une personne.
- **Couverture** : orientée France (registres français) ; les sources internationales
  dépendent des clés configurées.
- **Quotas** : les offres gratuites des API sont limitées (voir le tableau des sources).

## Avertissement

LEON est fourni « en l'état ». L'utilisateur est seul responsable de la licéité de ses
recherches et de l'usage des informations obtenues. La documentation RGPD fournie
ne constitue pas un conseil juridique.

### Tests contre les vraies sources

`pytest -m live` interroge réellement chaque source (les connecteurs à clé absente sont ignorés). En CI, le job « Sources réelles » le lance avec le secret GitHub `LEON_BRAVE_API_KEY` ; il est informatif et ne bloque pas les PR.
