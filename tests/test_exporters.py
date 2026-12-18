import json

from leon.exporters import to_json, to_markdown
from tests._core_fakes import make_report


def test_to_json_roundtrip():
    r = make_report("j1")
    data = json.loads(to_json(r))
    assert data["id"] == "j1"
    assert data["findings"][0]["source"]["connector"] == "fake_ok"
    assert data["query"]["full_name"] == "Jeanne Dupont"


def test_to_markdown_contents():
    md = to_markdown(make_report("m1"))
    assert md.startswith("# Rapport LEON le Veilleur — Jeanne Dupont")
    assert "Vérification d'un partenaire" in md
    assert "Vérification d'un futur fournisseur" in md
    assert "conservé 30 jours" in md
    # tableau des statuts
    assert "| fake_ok | OK | 2 | 12 |" in md
    assert "| brave | ignoré |" in md
    # regroupement par catégorie
    assert "### Réseaux sociaux et profils professionnels (1)" in md
    assert "### Entreprises et mandats (1)" in md
    # pertinence, attribution, licence, also_seen_in, attributs
    assert "pertinence : 87 %" in md
    assert "**Fake OK** (`fake_ok`)" in md
    assert "licence : Licence Ouverte 2.0" in md
    assert "Également vu dans" in md and "**Pappers** (`pappers`)" in md
    assert "siren : 123456789" in md
    # les pipes sont échappés
    assert "Profil \\| pro" in md


def test_to_markdown_empty():
    md = to_markdown(make_report("e", findings=[]))
    assert "Aucun résultat." in md
