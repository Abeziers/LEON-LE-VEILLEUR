from __future__ import annotations

from datetime import UTC, datetime

import pytest

from leon.models import Category, Finding, PersonQuery, SourceRef
from leon.resolution import process
from leon.resolution.dedup import deduplicate
from leon.resolution.normalize import NameMatch, NameModel, canonical_url, normalize_text
from leon.resolution.scoring import REASONS_KEY, score


def src(connector: str = "brave", url: str | None = None, name: str | None = None) -> SourceRef:
    return SourceRef(connector=connector, name=name or connector.title(), url=url)


def mk(
    title: str,
    *,
    category: Category = Category.WEB,
    url: str | None = None,
    summary: str | None = None,
    connector: str = "brave",
    attributes: dict | None = None,
    published_at: datetime | None = None,
) -> Finding:
    return Finding(
        category=category,
        title=title,
        summary=summary,
        url=url,
        published_at=published_at,
        source=src(connector, url),
        attributes=attributes or {},
    )


@pytest.fixture
def query() -> PersonQuery:
    return PersonQuery(first_name="Jean-Pierre", last_name="Dupont")


# ---------------------------------------------------------------- normalisation


def test_normalize_text_accents_case_punctuation():
    assert normalize_text("  Éloïse  D'ARCY-Müller!! ") == "eloise d arcy muller"
    assert normalize_text(None) == ""


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Jean-Pierre Dupont", NameMatch.FULL),
        ("JEAN PIERRE DUPONT", NameMatch.FULL),
        ("Jean Pierre Dupont, directeur", NameMatch.FULL),
        ("DUPONT Jean-Pierre", NameMatch.FULL),  # ordre inversé des registres
        ("Dupont, Jean Pierre", NameMatch.FULL),
        ("Jeanpierre Dupont", NameMatch.FULL),
        ("Jean Dupont", NameMatch.PARTIAL_FIRST),
        ("DUPONT Pierre", NameMatch.PARTIAL_FIRST),
        ("J.-P. Dupont", NameMatch.INITIALS),
        ("J. Dupont", NameMatch.INITIALS),
        ("JP Dupont", NameMatch.INITIALS),
        ("Dupont J.", NameMatch.INITIALS),
        ("Marie Dupont", NameMatch.LAST_ONLY),
        ("Jean-Pierre Martin", NameMatch.NONE),
        ("Duponteau Jean-Pierre", NameMatch.NONE),  # pas de correspondance de sous-mot
        ("", NameMatch.NONE),
    ],
)
def test_name_match_levels(query, text, expected):
    model = NameModel.from_names(query.first_name, query.last_name)
    assert model.match(text) == expected


def test_name_match_accents_and_particles():
    model = NameModel.from_names("Hélène", "de La Fontaine")
    assert model.match("helene DE LA FONTAINE") == NameMatch.FULL
    assert model.match("Hélène Fontaine") == NameMatch.FULL  # particules ignorées
    assert model.match("FONTAINE (de la) Hélène") == NameMatch.FULL
    assert model.match("Hélène Delafontaine") == NameMatch.FULL  # forme soudée
    assert model.match("H. de la Fontaine") == NameMatch.INITIALS
    assert model.match("Jean de la Fontaine") == NameMatch.LAST_ONLY

    model = NameModel.from_names("Ludwig", "van Beethoven")
    assert model.match("BEETHOVEN Ludwig van") == NameMatch.FULL
    assert model.match("Ludwig Van Beethoven") == NameMatch.FULL


def test_name_made_only_of_particles_is_kept():
    model = NameModel.from_names("Anne", "Le")
    assert model.match("Anne LE") == NameMatch.FULL


@pytest.mark.parametrize(
    "a, b",
    [
        ("https://www.example.com/page/", "http://example.com/page"),
        ("https://example.com/a?utm_source=x&utm_medium=y", "https://example.com/a"),
        ("https://example.com/a?fbclid=123&b=2&a=1", "https://example.com/a?a=1&b=2"),
        ("https://example.com/a?gclid=abc#section", "https://example.com/a"),
        ("https://fr.linkedin.com/in/jpdupont", "https://www.linkedin.com/in/jpdupont/"),
        ("https://EXAMPLE.com:443/Path", "https://example.com/Path"),
        ("https://fr.m.wikipedia.org/wiki/X", "https://fr.wikipedia.org/wiki/X"),
        ("https://m.facebook.com/jp", "https://facebook.com/jp"),
    ],
)
def test_canonical_url_equivalences(a, b):
    assert canonical_url(a) == canonical_url(b)


def test_canonical_url_keeps_meaningful_differences():
    assert canonical_url("https://example.com/a?id=1") != canonical_url(
        "https://example.com/a?id=2"
    )
    assert canonical_url("https://example.com/Path") != canonical_url("https://example.com/path")
    assert canonical_url("https://example.com:8080/a") == "https://example.com:8080/a"
    assert canonical_url(None) is None
    assert canonical_url("https://example.com/") == "https://example.com"


# ---------------------------------------------------------------- déduplication


def test_dedup_same_canonical_url_merges_and_records_sources(query):
    a = mk(
        "Jean-Pierre Dupont - LinkedIn",
        category=Category.SOCIAL,
        url="https://fr.linkedin.com/in/jpdupont?trk=abc",
        connector="brave",
    )
    b = mk(
        "Jean-Pierre Dupont | LinkedIn",
        category=Category.SOCIAL,
        url="https://www.linkedin.com/in/jpdupont/",
        summary="Directeur commercial chez Acme",
        connector="google",
        attributes={"network": "linkedin"},
    )
    out = process([a, b], query)
    assert len(out) == 1
    f = out[0]
    assert f.source.connector == "google"  # le plus riche est principal
    assert [r.connector for r in f.also_seen_in] == ["brave"]
    assert f.attributes["network"] == "linkedin"


def test_dedup_does_not_mutate_inputs(query):
    a = mk("Jean-Pierre Dupont", url="https://example.com/a", attributes={"x": "1"})
    b = mk("Jean-Pierre Dupont", url="https://example.com/a/", connector="other",
           attributes={"y": "2"})  # fmt: skip
    before_a, before_b = a.model_dump(), b.model_dump()
    process([a, b], query)
    assert a.model_dump() == before_a
    assert b.model_dump() == before_b


def test_merge_attributes_does_not_overwrite_non_empty_values():
    rich = mk("T", url="https://e.com/x", summary="long résumé",
              attributes={"role": "Président", "ville": "", "a": 1, "b": 2})  # fmt: skip
    poor = mk("T", url="https://e.com/x", connector="other",
              attributes={"role": "Gérant", "ville": "Lyon", "c": "3"})  # fmt: skip
    [merged] = deduplicate([poor, rich])
    assert merged.attributes["role"] == "Président"
    assert merged.attributes["ville"] == "Lyon"
    assert merged.attributes["c"] == "3"
    assert merged.summary == "long résumé"


def test_also_seen_in_has_no_duplicates():
    s = mk("T", url="https://e.com/x", connector="brave")
    s2 = mk("T", url="https://e.com/x?utm_source=z", connector="brave")
    other = mk("T", url="https://e.com/x", connector="google")
    other.also_seen_in.append(src("brave", "https://e.com/x"))
    [merged] = deduplicate([s, s2, other])
    keys = [(r.connector, str(r.url)) for r in merged.also_seen_in]
    assert len(keys) == len(set(keys))
    assert {r.connector for r in merged.also_seen_in} | {merged.source.connector} == {
        "brave",
        "google",
    }


def test_siren_merge_across_connectors(query):
    a = mk(
        "ACME SAS",
        category=Category.COMPANY,
        url="https://annuaire-entreprises.data.gouv.fr/entreprise/123456789",
        connector="recherche_entreprises",
        attributes={"siren": "123 456 789", "role": "Président"},
    )
    b = mk(
        "Acme",
        category=Category.COMPANY,
        url="https://www.pappers.fr/entreprise/acme-123456789",
        connector="pappers",
        summary="Société par actions simplifiée",
        attributes={"siren": 123456789, "role": "PRESIDENT", "ville": "Lyon"},
    )
    c = mk(
        "ACME SAS (établissement)",
        category=Category.COMPANY,
        connector="sirene",
        attributes={"siret": "12345678900012", "role": "président"},
    )
    out = process([a, b, c], query)
    assert len(out) == 1
    assert out[0].source.connector == "pappers"
    assert {r.connector for r in out[0].also_seen_in} == {"recherche_entreprises", "sirene"}


def test_siren_different_roles_are_not_merged(query):
    a = mk("ACME", category=Category.COMPANY, connector="a",
           attributes={"siren": "123456789", "role": "Président"})  # fmt: skip
    b = mk("ACME", category=Category.COMPANY, connector="b",
           attributes={"siren": "123456789", "role": "Commissaire aux comptes"})  # fmt: skip
    roleless = mk("ACME", category=Category.COMPANY, connector="c",
                  attributes={"siren": "123456789"})  # fmt: skip
    out = deduplicate([a, b, roleless])
    assert len(out) == 3  # ambigu : le résultat sans fonction n'est rattaché à aucun


def test_siren_roleless_joins_single_role_group():
    a = mk("ACME", category=Category.COMPANY, connector="a",
           attributes={"siren": "123456789", "role": "Président"})  # fmt: skip
    b = mk("ACME", category=Category.COMPANY, connector="b", attributes={"siren": "123456789"})
    assert len(deduplicate([a, b])) == 1


def test_different_sirens_not_merged_even_with_same_title():
    a = mk("ACME HOLDING SAS société", category=Category.COMPANY, connector="a",
           attributes={"siren": "111111111"})  # fmt: skip
    b = mk("ACME HOLDING SAS société", category=Category.COMPANY, connector="b",
           attributes={"siren": "222222222"})  # fmt: skip
    assert len(deduplicate([a, b])) == 2


def test_fuzzy_title_merge_same_category(query):
    t = datetime(2024, 3, 1, tzinfo=UTC)
    a = mk("Jean-Pierre Dupont nommé directeur général d'Acme", category=Category.NEWS,
           url="https://lemonde.fr/a", connector="newsapi", published_at=t)  # fmt: skip
    b = mk("Jean Pierre Dupont nommé directeur général d’Acme !", category=Category.NEWS,
           url="https://lefigaro.fr/b", connector="gdelt", published_at=t)  # fmt: skip
    web = mk("Jean-Pierre Dupont nommé directeur général d'Acme", category=Category.WEB,
             url="https://blog.example/c")  # fmt: skip
    out = deduplicate([a, b, web], frozenset({"jean", "pierre", "dupont"}))
    assert len(out) == 2  # pas de fusion entre catégories
    news = next(f for f in out if f.category == Category.NEWS)
    assert len(news.also_seen_in) == 1


def test_fuzzy_title_does_not_merge_homonym_profiles_or_bare_names(query):
    names = frozenset({"jean", "pierre", "dupont"})
    # Titres identiques, URLs différentes du même site : deux profils homonymes.
    p1 = mk("Jean-Pierre Dupont - Ingénieur - LinkedIn", category=Category.SOCIAL,
            url="https://linkedin.com/in/jpd1")  # fmt: skip
    p2 = mk("Jean-Pierre Dupont - Ingénieur - LinkedIn", category=Category.SOCIAL,
            url="https://linkedin.com/in/jpd2")  # fmt: skip
    # Titres réduits au nom : rien ne prouve qu'il s'agit de la même page.
    w1 = mk("Jean-Pierre Dupont", url="https://site-a.example/jpd")
    w2 = mk("Jean-Pierre Dupont", url="https://site-b.example/jpd")
    # Même site, deux articles distincts au titre proche.
    n1 = mk("Jean-Pierre Dupont réélu maire de Villeneuve", category=Category.NEWS,
            url="https://journal.example/2014")  # fmt: skip
    n2 = mk("Jean-Pierre Dupont réélu maire de Villeneuve", category=Category.NEWS,
            url="https://journal.example/2020")  # fmt: skip
    assert len(deduplicate([p1, p2, w1, w2, n1, n2], names)) == 6


def test_fuzzy_title_respects_publication_dates():
    a = mk("Résultats annuels du groupe Acme en hausse", category=Category.NEWS,
           url="https://a.example/1", published_at=datetime(2020, 1, 1, tzinfo=UTC))  # fmt: skip
    b = mk("Résultats annuels du groupe Acme en hausse", category=Category.NEWS,
           url="https://b.example/1", published_at=datetime(2023, 1, 1, tzinfo=UTC))  # fmt: skip
    assert len(deduplicate([a, b])) == 2


def test_dissimilar_titles_not_merged():
    a = mk("Jean-Pierre Dupont nommé directeur général d'Acme", category=Category.NEWS)
    b = mk("Jean-Pierre Dupont quitte la direction d'Acme", category=Category.NEWS)
    assert len(deduplicate([a, b])) == 2


# ---------------------------------------------------------------- scoring


def test_scoring_full_vs_partial_vs_absent(query):
    full = score(mk("Jean-Pierre Dupont - Biographie"), query)
    initials = score(mk("J.-P. Dupont - Biographie"), query)
    last = score(mk("Marie Dupont - Biographie"), query)
    absent = score(mk("Recette de la tarte aux pommes"), query)
    assert full.relevance > initials.relevance > last.relevance > absent.relevance
    assert absent.relevance < 0.1
    assert full.attributes[REASONS_KEY][0].startswith("Nom complet trouvé")
    assert "absent" in absent.attributes[REASONS_KEY][0]


def test_scoring_inverted_registry_name_in_attributes(query):
    f = mk("ACME SAS", category=Category.COMPANY,
           attributes={"siren": "123456789", "dirigeant": "DUPONT Jean-Pierre"})  # fmt: skip
    s = score(f, query)
    assert any("données structurées" in r for r in s.attributes[REASONS_KEY])
    assert s.relevance >= 0.6


def test_scoring_split_first_last_attributes(query):
    f = mk("ACME SAS", category=Category.COMPANY,
           attributes={"nom": "DUPONT", "siren": "1", "prenoms": "Jean Pierre Marcel"})  # fmt: skip
    assert score(f, query).attributes[REASONS_KEY][0].startswith("Nom complet")


def test_scoring_hints_boost_and_disambiguate_homonyms():
    q = PersonQuery(first_name="Jean", last_name="Dupont", company="Acme", city="Lyon",
                    keywords=["cybersécurité"])  # fmt: skip
    right = mk("Jean Dupont - Acme", summary="Expert en cybersécurité basé à Lyon.",
               url="https://a.example/1")  # fmt: skip
    homonym = mk("Jean Dupont - Boulangerie", summary="Artisan boulanger à Brest.",
                 url="https://b.example/2")  # fmt: skip
    out = process([homonym, right], q)
    assert out[0].url == right.url
    assert out[0].relevance > out[1].relevance
    reasons = out[0].attributes[REASONS_KEY]
    assert any("Acme" in r for r in reasons)
    assert any("Lyon" in r for r in reasons)
    assert any("cybersécurité" in r for r in reasons)


def test_hint_matching_is_accent_insensitive():
    q = PersonQuery(first_name="Jean", last_name="Dupont", city="Orléans")
    s = score(mk("Jean Dupont", summary="installé à ORLEANS"), q)
    assert any("Orléans" in r for r in s.attributes[REASONS_KEY])


def test_hints_without_name_are_capped(query):
    q = query.model_copy(update={"company": "Acme", "city": "Lyon", "keywords": ["vente"]})
    f = mk("Acme ouvre un bureau à Lyon", category=Category.COMPANY,
           summary="vente", attributes={"siren": "1"})  # fmt: skip
    f.also_seen_in = [src("a"), src("b"), src("c")]
    s = score(f, q)
    assert s.relevance <= 0.25
    assert any("plafonné" in r for r in s.attributes[REASONS_KEY])


def test_corroboration_bonus(query):
    single = mk("Jean-Pierre Dupont, conférence", url="https://x.example/1")
    corroborated = single.model_copy(deep=True)
    corroborated.also_seen_in = [src("google"), src("bing")]
    a, b = score(single, query), score(corroborated, query)
    assert b.relevance == pytest.approx(a.relevance + 0.10)
    assert any("Confirmé par 2 autres sources" == r for r in b.attributes[REASONS_KEY])


def test_corroboration_ignores_same_connector(query):
    f = mk("Jean-Pierre Dupont", connector="brave")
    f.also_seen_in = [src("brave", "https://other.example")]
    assert score(f, query).relevance == score(mk("Jean-Pierre Dupont"), query).relevance


def test_source_trust_by_category(query):
    web = score(mk("Jean-Pierre Dupont"), query)
    company = score(mk("Jean-Pierre Dupont", category=Category.COMPANY), query)
    legal = score(mk("Jean-Pierre Dupont", category=Category.LEGAL), query)
    enc = score(mk("Jean-Pierre Dupont", category=Category.ENCYCLOPEDIA), query)
    assert company.relevance > web.relevance
    assert legal.relevance > web.relevance
    assert enc.relevance > web.relevance


def test_relevance_clamped_to_one():
    q = PersonQuery(first_name="Jean", last_name="Dupont", company="Acme", city="Lyon",
                    keywords=["a1", "b2", "c3"])  # fmt: skip
    f = mk("Jean Dupont Acme Lyon a1 b2 c3", category=Category.COMPANY)
    f.also_seen_in = [src("x"), src("y"), src("z"), src("w")]
    assert score(f, q).relevance == 1.0


def test_previous_reasons_are_ignored_and_replaced(query):
    f = mk("Recette", attributes={REASONS_KEY: ["Jean-Pierre Dupont"]})
    out = process([f], query)
    assert out[0].relevance < 0.1
    assert "Jean-Pierre Dupont" not in out[0].attributes[REASONS_KEY]
    assert f.attributes[REASONS_KEY] == ["Jean-Pierre Dupont"]


# ---------------------------------------------------------------- process / tri


def test_process_empty(query):
    assert process([], query) == []


def test_process_sorted_by_relevance_then_category_then_date(query):
    old = datetime(2020, 1, 1, tzinfo=UTC)
    new = datetime(2024, 1, 1, tzinfo=UTC)
    findings = [
        mk("Sans rapport", url="https://z.example"),
        mk("Jean-Pierre Dupont ancien", category=Category.NEWS, url="https://n.example/1",
           published_at=old),
        mk("Jean-Pierre Dupont récent", category=Category.NEWS, url="https://n.example/2",
           published_at=new),
        mk("Jean-Pierre Dupont sans date", category=Category.NEWS, url="https://n.example/3"),
        mk("Jean-Pierre Dupont", category=Category.COMPANY, url="https://c.example",
           attributes={"siren": "123456789"}),
    ]  # fmt: skip
    out = process(findings, query)
    assert all(f.relevance is not None and 0 <= f.relevance <= 1 for f in out)
    rel = [f.relevance for f in out]
    assert rel == sorted(rel, reverse=True)
    assert out[0].category == Category.COMPANY
    assert [str(f.url) for f in out[1:4]] == [
        "https://n.example/2",
        "https://n.example/1",
        "https://n.example/3",
    ]
    assert out[-1].title == "Sans rapport"


def test_process_tie_break_category_order(query):
    # Même pertinence forcée : seul l'ordre des catégories départage.
    a = mk("Jean-Pierre Dupont", category=Category.LEGAL, url="https://l.example")
    b = mk("Jean-Pierre Dupont", category=Category.COMPANY, url="https://c.example")
    out = process([a, b], query)
    assert out[0].relevance == out[1].relevance
    assert [f.category for f in out] == [Category.COMPANY, Category.LEGAL]


def test_process_naive_and_aware_dates_mixed(query):
    a = mk("Jean-Pierre Dupont a", category=Category.NEWS, url="https://a.example",
           published_at=datetime(2024, 1, 1))  # fmt: skip
    b = mk("Jean-Pierre Dupont b", category=Category.NEWS, url="https://b.example",
           published_at=datetime(2023, 1, 1, tzinfo=UTC))  # fmt: skip
    out = process([b, a], query)
    assert [str(f.url) for f in out] == ["https://a.example/", "https://b.example/"]


def test_process_homonyms_end_to_end():
    q = PersonQuery(first_name="Éloïse", last_name="Martin", city="Nantes")
    findings = [
        mk("Eloise MARTIN - Avocate à Nantes", url="https://avocats.example/em",
           connector="brave"),
        mk("Éloïse Martin – avocate à Nantes", url="https://www.avocats.example/em/?utm_source=g",
           connector="google", summary="Cabinet Martin, droit des affaires"),
        mk("Éloïse Martin - Championne de judo", url="https://sport.example/em"),
        mk("Paul Martin à Nantes", url="https://p.example"),
    ]  # fmt: skip
    out = process(findings, q)
    assert len(out) == 3
    assert "avocats.example" in str(out[0].url)
    assert out[0].also_seen_in and out[0].also_seen_in[0].connector == "brave"
    assert out[0].relevance > out[1].relevance > out[2].relevance
    assert out[2].title == "Paul Martin à Nantes"
