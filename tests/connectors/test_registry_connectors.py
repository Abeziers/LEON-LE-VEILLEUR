"""Tests des connecteurs de registres (entreprises / annonces légales). Tout est mocké (respx)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from leon.config import Settings
from leon.connectors import bodacc, insee_sirene, opencorporates, pappers, recherche_entreprises
from leon.connectors.base import ConnectorSkipped, registry
from leon.models import Category, PersonQuery


def make_settings(**overrides) -> Settings:
    base = {
        "pappers_api_key": None,
        "insee_api_key": None,
        "opencorporates_api_token": None,
        "max_results_per_connector": 20,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as c:
        yield c


QUERY = PersonQuery(first_name="Jean", last_name="Dupont", city="Lyon", company="Boulangerie")


# --------------------------------------------------------------------------- recherche_entreprises

RE_PAYLOAD = {
    "results": [
        {
            "siren": "812345678",
            "nom_complet": "BOULANGERIE DUPONT",
            "nom_raison_sociale": "BOULANGERIE DUPONT",
            "siege": {
                "adresse": "12 RUE DE LA REPUBLIQUE 69002 LYON",
                "libelle_commune": "LYON",
                "code_postal": "69002",
                "activite_principale": "10.71C",
            },
            "activite_principale": "10.71C",
            "date_creation": "2015-06-01",
            "etat_administratif": "A",
            "nature_juridique": "5499",
            "dirigeants": [
                {
                    "nom": "DUPONT",
                    "prenoms": "Jean Michel",
                    "annee_de_naissance": "1975",
                    "qualite": "Gérant",
                    "type_dirigeant": "personne physique",
                },
                {
                    "nom": "MARTIN",
                    "prenoms": "Claire",
                    "qualite": "Associé",
                    "type_dirigeant": "personne physique",
                },
                {
                    "siren": "999999999",
                    "denomination": "AUDIT SA",
                    "qualite": "Commissaire aux comptes titulaire",
                    "type_dirigeant": "personne morale",
                },
            ],
        },
        {
            "siren": "498765432",
            "nom_complet": "SCI LES TILLEULS",
            "siege": {"adresse": "1 AV FOCH 75016 PARIS", "libelle_commune": "PARIS"},
            "activite_principale": "68.20B",
            "date_creation": "2007-03-12",
            "etat_administratif": "C",
            "dirigeants": [
                {"nom": "DUPONT", "prenoms": "Jean", "qualite": "Gérant"},
                {"nom": "DUPONT", "prenoms": "Pierre", "qualite": "Associé"},
            ],
        },
    ],
    "total_results": 2,
    "page": 1,
    "per_page": 20,
    "total_pages": 1,
}


@respx.mock
async def test_recherche_entreprises_parses_mandates(client):
    route = respx.get(recherche_entreprises.API_URL).mock(
        return_value=httpx.Response(200, json=RE_PAYLOAD)
    )
    settings = make_settings()
    connector = recherche_entreprises.RechercheEntreprisesConnector(settings, client)
    findings = await connector.search(QUERY)

    req = route.calls.last.request
    assert req.url.params["nom_personne"] == "Dupont"
    assert req.url.params["prenoms_personne"] == "Jean"
    assert req.url.params["type_personne"] == "dirigeant"
    assert req.headers["user-agent"] == settings.user_agent

    assert len(findings) == 2  # Claire Martin, Pierre Dupont et la personne morale exclus
    first = findings[0]
    assert first.category == Category.COMPANY
    assert first.attributes["siren"] == "812345678"
    assert first.attributes["role"] == "Gérant"
    assert first.attributes["naf"] == "10.71C"
    assert first.attributes["city"] == "LYON"
    assert first.attributes["status"] == "active"
    assert first.attributes["city_match"] is True
    assert first.attributes["company_match"] is True
    assert str(first.url) == "https://annuaire-entreprises.data.gouv.fr/entreprise/812345678"
    assert first.source.connector == "recherche_entreprises"
    assert first.source.license == "Licence Ouverte 2.0"
    assert str(first.source.url) == str(first.url)
    assert findings[1].attributes["status"] == "cessée"
    assert findings[1].attributes["city_match"] is False


@respx.mock
async def test_recherche_entreprises_respects_max_results(client):
    respx.get(recherche_entreprises.API_URL).mock(return_value=httpx.Response(200, json=RE_PAYLOAD))
    connector = recherche_entreprises.RechercheEntreprisesConnector(
        make_settings(max_results_per_connector=1), client
    )
    findings = await connector.search(QUERY)
    assert len(findings) == 1


@respx.mock
async def test_recherche_entreprises_http_error(client):
    respx.get(recherche_entreprises.API_URL).mock(return_value=httpx.Response(429))
    connector = recherche_entreprises.RechercheEntreprisesConnector(make_settings(), client)
    with pytest.raises(RuntimeError, match="429"):
        await connector.search(QUERY)


@respx.mock
async def test_recherche_entreprises_empty(client):
    respx.get(recherche_entreprises.API_URL).mock(
        return_value=httpx.Response(200, json={"results": [], "total_pages": 0})
    )
    connector = recherche_entreprises.RechercheEntreprisesConnector(make_settings(), client)
    assert await connector.search(QUERY) == []


# --------------------------------------------------------------------------- pappers

PAPPERS_PAYLOAD = {
    "resultats": [
        {
            "nom": "DUPONT",
            "prenom": "Jean",
            "prenom_usuel": "Jean",
            "date_de_naissance_formate": "03/1975",
            "nationalite": "Française",
            "entreprises": [
                {
                    "siren": "812345678",
                    "nom_entreprise": "BOULANGERIE DUPONT",
                    "qualites": ["Gérant"],
                    "actuel": True,
                    "date_prise_de_poste": "2015-06-01",
                    "siege": {
                        "adresse_ligne_1": "12 RUE DE LA REPUBLIQUE",
                        "code_postal": "69002",
                        "ville": "LYON",
                    },
                    "code_naf": "10.71C",
                    "libelle_code_naf": "Boulangerie et boulangerie-pâtisserie",
                    "forme_juridique": "SARL, société à responsabilité limitée",
                    "date_creation": "2015-06-01",
                    "entreprise_cessee": False,
                },
                {
                    "siren": "498765432",
                    "nom_entreprise": "SCI LES TILLEULS",
                    "qualite": "Gérant",
                    "actuel": False,
                    "date_depart_de_poste": "2020-01-31",
                    "siege": {"code_postal": "75016", "ville": "PARIS"},
                    "entreprise_cessee": True,
                },
            ],
        },
        {"nom": "DURAND", "prenom": "Jean", "entreprises": [{"siren": "111111111"}]},
    ],
    "total": 2,
}


@respx.mock
async def test_pappers_parses_mandates(client):
    route = respx.get(pappers.API_URL).mock(return_value=httpx.Response(200, json=PAPPERS_PAYLOAD))
    connector = pappers.PappersConnector(make_settings(pappers_api_key="secret"), client)
    findings = await connector.search(QUERY)

    params = route.calls.last.request.url.params
    assert params["api_token"] == "secret"
    assert params["q"] == "Jean Dupont"

    assert [f.attributes["siren"] for f in findings] == ["812345678", "498765432"]
    first = findings[0]
    assert first.category == Category.COMPANY
    assert first.attributes["role"] == "Gérant"
    assert first.attributes["naf_label"] == "Boulangerie et boulangerie-pâtisserie"
    assert first.attributes["current_mandate"] is True
    assert first.attributes["city_match"] is True
    assert str(first.url) == "https://www.pappers.fr/entreprise/812345678"
    assert first.source.name == "Pappers"
    assert first.source.license
    second = findings[1]
    assert second.attributes["status"] == "cessée"
    assert second.attributes["mandate_end"] == "2020-01-31"
    assert "mandat terminé" in (second.summary or "")


async def test_pappers_skipped_without_key(client):
    connector = pappers.PappersConnector(make_settings(), client)
    assert not connector.is_configured()
    with pytest.raises(ConnectorSkipped):
        await connector.search(QUERY)


@respx.mock
async def test_pappers_auth_error_hides_token(client):
    respx.get(pappers.API_URL).mock(return_value=httpx.Response(401, json={"error": "bad"}))
    connector = pappers.PappersConnector(make_settings(pappers_api_key="supersecret"), client)
    with pytest.raises(RuntimeError) as exc:
        await connector.search(QUERY)
    assert "401" in str(exc.value)
    assert "supersecret" not in str(exc.value)


@respx.mock
async def test_pappers_not_found_returns_empty(client):
    respx.get(pappers.API_URL).mock(return_value=httpx.Response(404, json={"error": "none"}))
    connector = pappers.PappersConnector(make_settings(pappers_api_key="k"), client)
    assert await connector.search(QUERY) == []


# --------------------------------------------------------------------------- insee_sirene

INSEE_PAYLOAD = {
    "header": {"statut": 200, "message": "OK", "total": 3, "debut": 0, "nombre": 3},
    "etablissements": [
        {
            "siren": "901234567",
            "nic": "00011",
            "siret": "90123456700011",
            "statutDiffusionEtablissement": "O",
            "etablissementSiege": True,
            "uniteLegale": {
                "etatAdministratifUniteLegale": "A",
                "statutDiffusionUniteLegale": "O",
                "dateCreationUniteLegale": "2021-09-15",
                "categorieJuridiqueUniteLegale": "1000",
                "sexeUniteLegale": "M",
                "nomUniteLegale": "DUPONT",
                "nomUsageUniteLegale": None,
                "prenom1UniteLegale": "JEAN",
                "prenom2UniteLegale": "PAUL",
                "prenomUsuelUniteLegale": "JEAN",
                "pseudonymeUniteLegale": None,
                "activitePrincipaleUniteLegale": "62.01Z",
            },
            "adresseEtablissement": {
                "numeroVoieEtablissement": "5",
                "typeVoieEtablissement": "RUE",
                "libelleVoieEtablissement": "MERCIERE",
                "codePostalEtablissement": "69002",
                "libelleCommuneEtablissement": "LYON 2E ARRONDISSEMENT",
            },
            "periodesEtablissement": [
                {
                    "dateFin": None,
                    "etatAdministratifEtablissement": "A",
                    "enseigne1Etablissement": None,
                    "denominationUsuelleEtablissement": "JD CONSEIL",
                }
            ],
        },
        {
            "siren": "902222222",
            "siret": "90222222200019",
            "uniteLegale": {
                "statutDiffusionUniteLegale": "P",
                "nomUniteLegale": "[ND]",
                "prenom1UniteLegale": "[ND]",
            },
        },
        {
            "siren": "903333333",
            "siret": "90333333300010",
            "uniteLegale": {
                "statutDiffusionUniteLegale": "O",
                "etatAdministratifUniteLegale": "C",
                "nomUniteLegale": "DUPONT",
                "prenom1UniteLegale": "JEANNE",
            },
            "adresseEtablissement": {"libelleCommuneEtablissement": "NANTES"},
        },
    ],
}


@respx.mock
async def test_insee_parses_entrepreneurs(client):
    route = respx.get(insee_sirene.API_URL).mock(
        return_value=httpx.Response(200, json=INSEE_PAYLOAD)
    )
    connector = insee_sirene.InseeSireneConnector(make_settings(insee_api_key="key123"), client)
    findings = await connector.search(QUERY)

    req = route.calls.last.request
    assert req.headers["X-INSEE-Api-Key-Integration"] == "key123"
    q = req.url.params["q"]
    assert 'nomUniteLegale:"DUPONT"' in q
    assert 'prenom1UniteLegale:"JEAN"' in q
    assert req.url.params["nombre"] == "20"

    assert len(findings) == 1  # diffusion partielle et « Jeanne » exclus
    f = findings[0]
    assert f.category == Category.COMPANY
    assert f.title == "Entrepreneur individuel — JD CONSEIL"
    assert f.attributes["siren"] == "901234567"
    assert f.attributes["naf"] == "62.01Z"
    assert f.attributes["city"] == "LYON 2E ARRONDISSEMENT"
    assert f.attributes["city_match"] is True
    assert f.attributes["status"] == "active"
    assert f.source.license == "Licence Ouverte 2.0"
    assert str(f.url) == "https://annuaire-entreprises.data.gouv.fr/entreprise/901234567"


def test_insee_query_escapes_quotes():
    q = insee_sirene.build_query(PersonQuery(first_name='Jean "X" Marc', last_name="D'Arc"))
    assert q.startswith('nomUniteLegale:"D\'ARC"')
    assert 'prenom1UniteLegale:"JEAN"' in q


@respx.mock
async def test_insee_404_means_no_result(client):
    respx.get(insee_sirene.API_URL).mock(
        return_value=httpx.Response(
            404, json={"header": {"statut": 404, "message": "Aucun élément trouvé"}}
        )
    )
    connector = insee_sirene.InseeSireneConnector(make_settings(insee_api_key="k"), client)
    assert await connector.search(QUERY) == []


@respx.mock
async def test_insee_server_error(client):
    respx.get(insee_sirene.API_URL).mock(return_value=httpx.Response(503))
    connector = insee_sirene.InseeSireneConnector(make_settings(insee_api_key="k"), client)
    with pytest.raises(RuntimeError, match="503"):
        await connector.search(QUERY)


async def test_insee_skipped_without_key(client):
    connector = insee_sirene.InseeSireneConnector(make_settings(), client)
    with pytest.raises(ConnectorSkipped):
        await connector.search(QUERY)


# --------------------------------------------------------------------------- opencorporates

OC_PAYLOAD = {
    "api_version": "0.4",
    "results": {
        "officers": [
            {
                "officer": {
                    "id": 123456789,
                    "uid": None,
                    "name": "DUPONT, Jean",
                    "position": "director",
                    "start_date": "2018-04-01",
                    "end_date": None,
                    "opencorporates_url": "https://opencorporates.com/officers/123456789",
                    "occupation": "CONSULTANT",
                    "inactive": False,
                    "nationality": "FRENCH",
                    "address": "10 Downing Street, London",
                    "company": {
                        "name": "DUPONT CONSULTING LTD",
                        "jurisdiction_code": "gb",
                        "company_number": "09876543",
                        "opencorporates_url": "https://opencorporates.com/companies/gb/09876543",
                    },
                }
            },
            {
                "officer": {
                    "id": 2,
                    "name": "Marie DUPONT",
                    "position": "secretary",
                    "opencorporates_url": "https://opencorporates.com/officers/2",
                    "company": {"name": "X", "jurisdiction_code": "us_de"},
                }
            },
        ],
        "page": 1,
        "per_page": 30,
        "total_pages": 1,
        "total_count": 2,
    },
}


@respx.mock
async def test_opencorporates_parses_officers(client):
    route = respx.get(opencorporates.API_URL).mock(
        return_value=httpx.Response(200, json=OC_PAYLOAD)
    )
    connector = opencorporates.OpenCorporatesConnector(
        make_settings(opencorporates_api_token="tok"), client
    )
    findings = await connector.search(QUERY)

    params = route.calls.last.request.url.params
    assert params["api_token"] == "tok"
    assert params["q"] == "Jean Dupont"

    assert len(findings) == 1
    f = findings[0]
    assert f.category == Category.COMPANY
    assert f.attributes["jurisdiction"] == "gb"
    assert f.attributes["company_number"] == "09876543"
    assert f.attributes["role"] == "director"
    assert f.attributes["country"] == "GB"
    assert f.attributes["inactive"] is False
    assert str(f.url) == "https://opencorporates.com/officers/123456789"
    assert f.published_at is not None and f.published_at.year == 2018
    assert "ODbL" in (f.source.license or "")


async def test_opencorporates_skipped_without_token(client):
    connector = opencorporates.OpenCorporatesConnector(make_settings(), client)
    with pytest.raises(ConnectorSkipped):
        await connector.search(QUERY)


@respx.mock
async def test_opencorporates_invalid_json(client):
    respx.get(opencorporates.API_URL).mock(return_value=httpx.Response(200, text="<html>oops"))
    connector = opencorporates.OpenCorporatesConnector(
        make_settings(opencorporates_api_token="tok"), client
    )
    with pytest.raises(RuntimeError, match="JSON"):
        await connector.search(QUERY)


# --------------------------------------------------------------------------- bodacc

BODACC_PAYLOAD = {
    "total_count": 3,
    "results": [
        {
            "id": "A202401234567",
            "publicationavis": "A",
            "publicationavis_facette": "Bodacc A",
            "parution": "20240112",
            "dateparution": "2024-01-17",
            "numeroannonce": 1234,
            "typeavis": "annonce",
            "typeavis_lib": "Avis initial",
            "familleavis": "collective",
            "familleavis_lib": "Procédures collectives",
            "numerodepartement": "69",
            "departement_nom_officiel": "Rhône",
            "tribunal": "TRIBUNAL DE COMMERCE DE LYON",
            "commercant": "BOULANGERIE DUPONT",
            "ville": "Lyon",
            "cp": "69002",
            "registre": ["812 345 678", "812345678"],
            "listepersonnes": json.dumps(
                {
                    "personne": {
                        "typePersonne": "pm",
                        "denomination": "BOULANGERIE DUPONT",
                        "administration": "Gérant : DUPONT Jean",
                    }
                }
            ),
            "jugement": json.dumps(
                {
                    "type": "initial",
                    "famille": "Jugement d'ouverture",
                    "nature": "Jugement d'ouverture d'une procédure de redressement judiciaire",
                    "date": "2024-01-10",
                }
            ),
            "url_complete": "https://www.bodacc.fr/pages/annonces-commerciales-detail/?q.id=id:A202401234567",
        },
        {
            "id": "B202300000001",
            "publicationavis": "B",
            "dateparution": "2023-05-02",
            "familleavis_lib": "Modifications diverses",
            "tribunal": "GREFFE DU TRIBUNAL DE COMMERCE DE PARIS",
            "commercant": "SCI LES TILLEULS",
            "ville": "Paris",
            "listepersonnes": {"personne": {"typePersonne": "pm", "denomination": "SCI"}},
            "modificationsgenerales": json.dumps(
                {"descriptif": "Modification du gérant. Gérant partant : Dupont Jean."}
            ),
        },
        {
            "id": "A202300000002",
            "dateparution": "2023-02-01",
            "familleavis_lib": "Créations",
            "commercant": "Jean Martin",
            "listepersonnes": json.dumps(
                {"personne": {"typePersonne": "pp", "nom": "Martin", "prenom": "Jean"}}
            ),
            "acte": json.dumps({"descriptif": "Associé : Paul Dupont"}),
        },
    ],
}


@respx.mock
async def test_bodacc_parses_announcements(client):
    route = respx.get(bodacc.API_URL).mock(return_value=httpx.Response(200, json=BODACC_PAYLOAD))
    settings = make_settings()
    connector = bodacc.BodaccConnector(settings, client)
    findings = await connector.search(QUERY)

    req = route.calls.last.request
    assert req.url.params["where"] == '"Jean Dupont"'
    assert req.url.params["order_by"] == "dateparution DESC"
    assert req.headers["user-agent"] == settings.user_agent

    assert len(findings) == 2  # la 3e annonce ne cite pas « Jean Dupont »
    f = findings[0]
    assert f.category == Category.LEGAL
    assert f.attributes["announcement_family"] == "Procédures collectives"
    assert f.attributes["collective_procedure"] is True
    assert f.attributes["tribunal"] == "TRIBUNAL DE COMMERCE DE LYON"
    assert f.attributes["siren"] == "812345678"
    assert f.attributes["judgment_date"] == "2024-01-10"
    assert "redressement judiciaire" in (f.attributes["judgment_nature"] or "")
    assert f.published_at is not None and f.published_at.date().isoformat() == "2024-01-17"
    assert str(f.url).endswith("id:A202401234567")
    assert f.source.license == "Licence Ouverte 2.0"
    second = findings[1]
    assert second.attributes["collective_procedure"] is False
    assert str(second.url) == bodacc.ANNONCE_URL.format(id="B202300000001")


@respx.mock
async def test_bodacc_http_error(client):
    respx.get(bodacc.API_URL).mock(return_value=httpx.Response(500))
    connector = bodacc.BodaccConnector(make_settings(), client)
    with pytest.raises(RuntimeError, match="500"):
        await connector.search(QUERY)


# --------------------------------------------------------------------------- registre commun


def test_registry_contains_company_connectors():
    ids = set(registry())
    assert {
        "recherche_entreprises",
        "pappers",
        "insee_sirene",
        "opencorporates",
        "bodacc",
    } <= ids


def test_required_settings_declared():
    assert pappers.PappersConnector.required_settings == ("pappers_api_key",)
    assert insee_sirene.InseeSireneConnector.required_settings == ("insee_api_key",)
    assert opencorporates.OpenCorporatesConnector.required_settings == ("opencorporates_api_token",)
    assert recherche_entreprises.RechercheEntreprisesConnector.required_settings == ()
    assert bodacc.BodaccConnector.required_settings == ()


@respx.mock
async def test_bodacc_matches_split_person_fields(client):
    record = {
        "id": "A202500000009",
        "dateparution": "2025-03-03",
        "familleavis_lib": "Radiations",
        "commercant": "DUPONT",
        "listepersonnes": json.dumps(
            {"personne": {"typePersonne": "pp", "nom": "DUPONT", "prenom": "Jean, Marc"}}
        ),
    }
    respx.get(bodacc.API_URL).mock(
        return_value=httpx.Response(200, json={"total_count": 1, "results": [record]})
    )
    findings = await bodacc.BodaccConnector(make_settings(), client).search(QUERY)
    assert len(findings) == 1
    assert findings[0].attributes["announcement_family"] == "Radiations"
