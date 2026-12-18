"""Exports d'un rapport : JSON et Markdown (en français), avec attribution des sources."""

from __future__ import annotations

import json
from datetime import datetime

from leon.models import Category, Finding, Report, SourceRef

CATEGORY_LABELS: dict[Category, str] = {
    Category.ENCYCLOPEDIA: "Encyclopédies",
    Category.COMPANY: "Entreprises et mandats",
    Category.LEGAL: "Annonces légales",
    Category.NEWS: "Presse et actualités",
    Category.SOCIAL: "Réseaux sociaux et profils professionnels",
    Category.CODE: "Code et open source",
    Category.WEB: "Web",
}

PURPOSE_LABELS: dict[str, str] = {
    "due_diligence": "Vérification d'un partenaire / fournisseur (due diligence)",
    "recruitment": "Vérification du parcours d'un candidat (recrutement)",
    "journalism": "Travail journalistique",
    "self_check": "Recherche sur soi-même (e-réputation)",
    "security": "Prévention de la fraude / sécurité",
    "other": "Autre finalité",
}


def to_json(report: Report) -> str:
    return json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2)


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    return dt.strftime("%d/%m/%Y %H:%M UTC") if dt.tzinfo else dt.strftime("%d/%m/%Y %H:%M")


def _md_escape(text: str) -> str:
    """Neutralise les caractères qui casseraient une ligne Markdown ou un tableau."""
    return " ".join(str(text).split()).replace("|", "\\|")


def _source_line(src: SourceRef) -> str:
    parts = [f"**{_md_escape(src.name)}** (`{src.connector}`)"]
    if src.url:
        parts.append(f"<{src.url}>")
    parts.append(f"consulté le {_fmt_dt(src.retrieved_at)}")
    if src.license:
        parts.append(f"licence : {_md_escape(src.license)}")
    return " — ".join(parts)


def _finding_md(f: Finding) -> list[str]:
    title = _md_escape(f.title)
    head = f"[{title}]({f.url})" if f.url else title
    rel = f" — pertinence : {round(f.relevance * 100)} %" if f.relevance is not None else ""
    lines = [f"#### {head}{rel}", ""]
    if f.summary:
        lines += [f"> {_md_escape(f.summary)}", ""]
    if f.published_at:
        lines.append(f"- Publié le : {_fmt_dt(f.published_at)}")
    for key, value in f.attributes.items():
        if value is None or value == "" or value == []:
            continue
        shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        lines.append(f"- {_md_escape(key)} : {_md_escape(shown)}")
    lines.append(f"- Source : {_source_line(f.source)}")
    if f.also_seen_in:
        lines.append("- Également vu dans :")
        lines += [f"  - {_source_line(s)}" for s in f.also_seen_in]
    lines.append("")
    return lines


def to_markdown(report: Report) -> str:
    q = report.query
    basis = str(report.purpose.basis)
    retention = (report.expires_at - report.created_at).days
    lines = [
        f"# Rapport LEON le Veilleur — {_md_escape(q.full_name)}",
        "",
        f"- Identifiant : `{report.id}`",
        f"- Créé le : {_fmt_dt(report.created_at)}",
        f"- Expire le : {_fmt_dt(report.expires_at)}",
        f"- Finalité : {PURPOSE_LABELS.get(basis, basis)}",
        f"- Justification : {_md_escape(report.purpose.note)}",
    ]
    hints = [
        ("Entreprise", q.company),
        ("Ville", q.city),
        ("Pays", q.country),
        ("Mots-clés", ", ".join(q.keywords) if q.keywords else None),
    ]
    lines += [f"- {label} : {_md_escape(v)}" for label, v in hints if v]
    lines += [
        "",
        f"> **Conservation limitée** : ce rapport est conservé {retention} jours puis "
        "supprimé automatiquement. Il ne contient que des informations issues de sources "
        "publiques et d'API officielles. Son utilisation est limitée à la finalité déclarée ; "
        "vous en êtes responsable en tant que responsable de traitement (RGPD). "
        "La personne concernée dispose d'un droit d'accès, de rectification et d'effacement.",
        "",
        "## Sources interrogées",
        "",
        "| Connecteur | Statut | Résultats | Durée (ms) | Message |",
        "|---|---|---|---|---|",
    ]
    for s in report.statuses:
        state = "ignoré" if s.skipped else ("OK" if s.ok else "erreur")
        lines.append(
            f"| {_md_escape(s.connector)} | {state} | {s.count} | {s.duration_ms} | "
            f"{_md_escape(s.message or '')} |"
        )
    lines += ["", f"## Résultats ({len(report.findings)})", ""]
    if not report.findings:
        lines += ["Aucun résultat.", ""]
    for cat, label in CATEGORY_LABELS.items():
        items = [f for f in report.findings if f.category == cat]
        if not items:
            continue
        lines += [f"### {label} ({len(items)})", ""]
        for f in items:
            lines += _finding_md(f)
    lines += [
        "---",
        "",
        "_Rapport généré par LEON le Veilleur. La pertinence est une estimation automatique "
        "de la probabilité qu'un élément concerne la bonne personne (risque d'homonymie) : "
        "vérifiez toujours les informations à la source._",
        "",
    ]
    return "\n".join(lines)
