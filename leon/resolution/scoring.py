"""Score de pertinence (0..1) : probabilité qu'un résultat concerne bien la personne recherchée.

Le score est additif et explicable ; chaque contribution ajoute une raison en français dans
``attributes["relevance_reasons"]``.

    base (correspondance du nom)    plein 0.55 | prénom partiel 0.35 | initiale 0.30
                                    nom seul 0.18 | absent 0.03
  + indices de la requête           entreprise +0.15, ville +0.10, mots-clés +0.05 (max +0.10)
  + corroboration                   +0.05 par autre connecteur (max +0.15)
  + confiance de la source          registre officiel +0.10, encyclopédie +0.08, presse +0.05...

Sans le nom (ni même le nom de famille), le score est plafonné à 0.25 : des indices seuls
(entreprise, ville) ne suffisent pas à rattacher un résultat à une personne.
"""

from __future__ import annotations

from rapidfuzz import fuzz

from leon.models import Category, Finding, PersonQuery

from .normalize import NameMatch, NameModel, contains_phrase, normalize_text

REASONS_KEY = "relevance_reasons"

NAME_BASE: dict[NameMatch, float] = {
    NameMatch.FULL: 0.55,
    NameMatch.PARTIAL_FIRST: 0.35,
    NameMatch.INITIALS: 0.30,
    NameMatch.LAST_ONLY: 0.18,
    NameMatch.NONE: 0.03,
}
NAME_REASON: dict[NameMatch, str] = {
    NameMatch.FULL: "Nom complet trouvé",
    NameMatch.PARTIAL_FIRST: "Nom trouvé avec une partie du prénom composé",
    NameMatch.INITIALS: "Nom trouvé avec l'initiale du prénom",
    NameMatch.LAST_ONLY: "Seul le nom de famille correspond",
    NameMatch.NONE: "Nom de la personne absent du résultat",
}

COMPANY_BONUS = 0.15
CITY_BONUS = 0.10
KEYWORD_BONUS = 0.05
KEYWORD_MAX = 0.10
CORROBORATION_BONUS = 0.05
CORROBORATION_MAX = 0.15
NO_NAME_CAP = 0.25

CATEGORY_TRUST: dict[Category, tuple[float, str | None]] = {
    Category.COMPANY: (0.10, "Source officielle (registre des entreprises)"),
    Category.LEGAL: (0.10, "Source officielle (annonces légales)"),
    Category.ENCYCLOPEDIA: (0.08, "Source encyclopédique"),
    Category.NEWS: (0.05, "Article de presse"),
    Category.CODE: (0.03, None),
    Category.SOCIAL: (0.02, None),
    Category.WEB: (0.0, None),
}

FIELD_LABELS = {"title": "titre", "summary": "résumé", "attributes": "données structurées"}

_FIRST_KEYS = ("first_name", "firstname", "prenom", "prenoms", "prénom", "prénoms", "given_name")
_LAST_KEYS = ("last_name", "lastname", "nom", "nom_famille", "family_name", "surname")


def _attr_texts(finding: Finding) -> list[str]:
    texts: list[str] = []
    for key, value in finding.attributes.items():
        if key == REASONS_KEY:
            continue
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, list):
            texts.extend(v for v in value if isinstance(v, str))
    return texts


def _split_name(finding: Finding) -> tuple[str | None, str | None]:
    """Registres : prénom(s) et nom souvent dans des champs séparés."""
    firsts = [finding.attributes.get(k) for k in _FIRST_KEYS]
    lasts = [finding.attributes.get(k) for k in _LAST_KEYS]
    first = next((v for v in firsts if isinstance(v, str) and v.strip()), None)
    last = next((v for v in lasts if isinstance(v, str) and v.strip()), None)
    return first, last


def _fields(finding: Finding) -> dict[str, list[str]]:
    return {
        "title": [finding.title],
        "summary": [finding.summary] if finding.summary else [],
        "attributes": _attr_texts(finding),
    }


def _mentions(texts: list[str], hint: str) -> bool:
    norm_hint = normalize_text(hint)
    if not norm_hint:
        return False
    for text in texts:
        if contains_phrase(text, hint):
            return True
        # Tolérance légère (forme juridique, faute de frappe) pour les indices assez longs.
        if len(norm_hint) >= 5 and fuzz.partial_ratio(norm_hint, normalize_text(text)) >= 90:
            return True
    return False


def score(finding: Finding, query: PersonQuery, model: NameModel | None = None) -> Finding:
    """Renvoie une copie de ``finding`` avec ``relevance`` et ``relevance_reasons`` remplis."""
    model = model or NameModel.from_names(query.first_name, query.last_name)
    fields = _fields(finding)
    all_texts = [t for texts in fields.values() for t in texts]
    reasons: list[str] = []

    best, where = NameMatch.NONE, None
    for field, texts in fields.items():
        for text in texts:
            m = model.match(text)
            if m > best:
                best, where = m, field
    first, last = _split_name(finding)
    if last and (m := model.match_parts(first, last)) > best:
        best, where = m, "attributes"
    value = NAME_BASE[best]
    reason = NAME_REASON[best]
    if where:
        reason += f" ({FIELD_LABELS[where]})"
    reasons.append(reason)

    if query.company and _mentions(all_texts, query.company):
        value += COMPANY_BONUS
        reasons.append(f"Entreprise « {query.company.strip()} » mentionnée")
    if query.city and _mentions(all_texts, query.city):
        value += CITY_BONUS
        reasons.append(f"Ville « {query.city.strip()} » mentionnée")
    kw_bonus = 0.0
    for kw in query.keywords:
        if kw.strip() and _mentions(all_texts, kw):
            kw_bonus += KEYWORD_BONUS
            reasons.append(f"Mot-clé « {kw.strip()} » trouvé")
    value += min(kw_bonus, KEYWORD_MAX)

    others = {ref.connector for ref in finding.also_seen_in} - {finding.source.connector}
    if others:
        value += min(CORROBORATION_BONUS * len(others), CORROBORATION_MAX)
        n = len(others)
        reasons.append(f"Confirmé par {n} autre{'s' if n > 1 else ''} source{'s' if n > 1 else ''}")

    trust, trust_reason = CATEGORY_TRUST.get(finding.category, (0.0, None))
    value += trust
    if trust_reason:
        reasons.append(trust_reason)

    if best == NameMatch.NONE and value > NO_NAME_CAP:
        value = NO_NAME_CAP
        reasons.append("Score plafonné : le nom n'apparaît pas")

    value = round(min(max(value, 0.0), 1.0), 3)
    attributes = dict(finding.attributes)
    attributes[REASONS_KEY] = reasons
    return finding.model_copy(update={"relevance": value, "attributes": attributes})
