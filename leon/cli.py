"""Interface en ligne de commande : `leon serve | search | purge | connectors`."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from leon import __version__
from leon.config import Settings, get_settings
from leon.models import PersonQuery, Purpose, PurposeBasis


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="leon", description="LEON le Veilleur — recherche OSINT éthique (sources publiques)"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Lancer l'interface web et l'API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    search = sub.add_parser("search", help="Rechercher une personne")
    search.add_argument("first_name", metavar="PRENOM")
    search.add_argument("last_name", metavar="NOM")
    search.add_argument(
        "--purpose",
        required=True,
        choices=[p.value for p in PurposeBasis],
        help="Finalité / base légale (obligatoire)",
    )
    search.add_argument(
        "--note", required=True, help="Justification de la finalité (10 caractères minimum)"
    )
    search.add_argument("--company", help="Entreprise (indice de désambiguïsation)")
    search.add_argument("--city", help="Ville (indice de désambiguïsation)")
    search.add_argument("--format", choices=["md", "json"], default="md", dest="fmt")
    search.add_argument("--connectors", help="Liste d'identifiants séparés par des virgules")

    sub.add_parser("purge", help="Supprimer les rapports expirés")
    sub.add_parser("connectors", help="Lister les connecteurs et leur configuration")
    return parser


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("leon.api.app:app", host=args.host, port=args.port)
    return 0


def _cmd_search(args: argparse.Namespace, settings: Settings) -> int:
    from leon.exporters import to_json, to_markdown
    from leon.orchestrator import run_search
    from leon.storage.db import AuditAction, Store

    try:
        query = PersonQuery(
            first_name=args.first_name,
            last_name=args.last_name,
            company=args.company,
            city=args.city,
        )
        purpose = Purpose(basis=PurposeBasis(args.purpose), note=args.note)
    except ValidationError as exc:
        print(f"Paramètres invalides :\n{exc}", file=sys.stderr)
        return 2
    ids = [c.strip() for c in args.connectors.split(",") if c.strip()] if args.connectors else None

    store = Store.from_settings(settings)
    try:
        store.purge_expired()
        try:
            report = asyncio.run(run_search(query, purpose, ids, settings=settings))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        store.save(report)
        store.audit_report(AuditAction.SEARCH, report)
    finally:
        store.close()
    print(to_json(report) if args.fmt == "json" else to_markdown(report))
    return 0


def _cmd_purge(settings: Settings) -> int:
    from leon.storage.db import AuditAction, Store

    store = Store.from_settings(settings)
    try:
        n = store.purge_expired()
        if n:
            store.audit(AuditAction.PURGE, purpose_note=f"{n} rapport(s) expiré(s) supprimé(s)")
    finally:
        store.close()
    print(f"{n} rapport(s) expiré(s) supprimé(s).")
    return 0


def _cmd_connectors(settings: Settings) -> int:
    from leon.connectors.base import registry
    from leon.orchestrator import connector_info

    infos = [connector_info(cls, settings) for cls in registry().values()]
    if not infos:
        print("Aucun connecteur enregistré.")
        return 0
    width = max(len(i["id"]) for i in infos)
    for i in sorted(infos, key=lambda x: x["id"]):
        state = "configuré" if i["configured"] else "non configuré"
        extra = ""
        if not i["configured"] and i["required_settings"]:
            extra = " (" + ", ".join(f"LEON_{s.upper()}" for s in i["required_settings"]) + ")"
        print(f"{i['id']:<{width}}  {i['name']} — {state}{extra}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "serve":
        return _cmd_serve(args)
    settings = get_settings()
    if args.command == "search":
        return _cmd_search(args, settings)
    if args.command == "purge":
        return _cmd_purge(settings)
    return _cmd_connectors(settings)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
