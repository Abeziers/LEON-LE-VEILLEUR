"""Tests des connecteurs web / presse / encyclopédie / code / social (HTTP entièrement mocké)."""

from __future__ import annotations

import httpx
import pytest
import respx

from leon.config import Settings
from leon.connectors._webutils import ConnectorError, build_query, parse_date
from leon.connectors.base import ConnectorSkipped
from leon.connectors.brave import BRAVE_ENDPOINT, BraveConnector
from leon.connectors.github import GITHUB_API, GitHubConnector
from leon.connectors.gnews import GNEWS_ENDPOINT, GNewsConnector
from leon.connectors.google_cse import GOOGLE_CSE_ENDPOINT, GoogleCSEConnector
from leon.connectors.google_news_rss import GOOGLE_NEWS_RSS, GoogleNewsRSSConnector
from leon.connectors.newsapi import NEWSAPI_ENDPOINT, NewsAPIConnector
from leon.connectors.social_profiles import (
    SocialProfilesConnector,
    build_site_queries,
    classify_url,
)
from leon.connectors.wikidata import WIKIDATA_API, WikidataConnector
from leon.connectors.wikipedia import WikipediaConnector, wikipedia_api
from leon.models import Category, PersonQuery

UA = "LEON-test/1.0"


def make_settings(**kw) -> Settings:
    base = {
        "brave_api_key": None,
        "google_cse_api_key": None,
        "google_cse_cx": None,
        "gnews_api_key": None,
        "newsapi_key": None,
        "github_token": None,
        "user_agent": UA,
        "max_results_per_connector": 20,
    }
    base.update(kw)
    return Settings(_env_file=None, **base)


@pytest.fixture
def query() -> PersonQuery:
    return PersonQuery(first_name="Jeanne", last_name="Dupont", company="Acme", city="Lyon")


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as c:
        yield c


# --------------------------------------------------------------------------- utilitaires


def test_build_query_quotes_name_and_adds_hints(query):
    assert build_query(query) == '"Jeanne Dupont" Acme Lyon'
    assert build_query(query, hints=False) == '"Jeanne Dupont"'


def test_clean_text():
    from leon.connectors._webutils import clean_text

    assert clean_text("<b>Jean</b>ne<br/>Dupont &amp; co") == "Jeanne Dupont & co"
    assert clean_text("   ") is None
    assert clean_text(None) is None


def test_parse_date_formats():
    assert parse_date("2024-03-01T10:00:00Z").tzinfo is not None
    assert parse_date("2024-03-01T10:00:00").year == 2024
    assert parse_date("Fri, 01 Mar 2024 10:00:00 GMT").month == 3
    assert parse_date("pas une date") is None
    assert parse_date(None) is None


# --------------------------------------------------------------------------- skipped


@pytest.mark.parametrize(
    "cls",
    [BraveConnector, GoogleCSEConnector, GNewsConnector, NewsAPIConnector, SocialProfilesConnector],
)
async def test_unconfigured_connectors_are_skipped(cls, client, query):
    conn = cls(make_settings(), client)
    assert not conn.is_configured()
    with pytest.raises(ConnectorSkipped):
        await conn.search(query)


async def test_google_cse_needs_both_settings(client, query):
    conn = GoogleCSEConnector(make_settings(google_cse_api_key="k"), client)
    with pytest.raises(ConnectorSkipped):
        await conn.search(query)


# --------------------------------------------------------------------------- Brave

BRAVE_PAYLOAD = {
    "type": "search",
    "query": {"original": '"Jeanne Dupont" Acme Lyon', "more_results_available": False},
    "web": {
        "type": "search",
        "results": [
            {
                "title": "Jeanne Dupont - <strong>Acme</strong>",
                "url": "https://acme.example.com/equipe/jeanne-dupont",
                "description": "Jeanne Dupont, directrice &amp; fondatrice d'Acme à Lyon.",
                "page_age": "2024-05-02T08:30:00",
                "age": "May 2, 2024",
                "profile": {"name": "Acme", "url": "https://acme.example.com"},
                "meta_url": {"hostname": "acme.example.com"},
            },
            {"title": "Sans URL"},
            {"title": "URL invalide", "url": "javascript:alert(1)"},
            {"url": "https://blog.example.org/jeanne"},
        ],
    },
}


@respx.mock
async def test_brave_parses_results(client, query):
    route = respx.get(BRAVE_ENDPOINT).mock(return_value=httpx.Response(200, json=BRAVE_PAYLOAD))
    conn = BraveConnector(make_settings(brave_api_key="secret"), client)
    findings = await conn.search(query)

    req = route.calls.last.request
    assert req.headers["X-Subscription-Token"] == "secret"
    assert req.headers["User-Agent"] == UA
    assert req.url.params["q"] == '"Jeanne Dupont" Acme Lyon'
    assert req.url.params["country"] == "FR"
    assert len(findings) == 2
    f = findings[0]
    assert f.category == Category.WEB
    assert f.title == "Jeanne Dupont - Acme"
    assert f.summary == "Jeanne Dupont, directrice & fondatrice d'Acme à Lyon."
    assert f.published_at is not None and f.published_at.year == 2024
    assert f.source.connector == "brave" and f.source.name == "Brave Search"
    assert str(f.source.url) == "https://acme.example.com/equipe/jeanne-dupont"
    assert f.attributes["site"] == "Acme"
    assert findings[1].title == "https://blog.example.org/jeanne"


@respx.mock
async def test_brave_paginates_and_respects_limit(client, query):
    def page(offset: int) -> dict:
        return {
            "query": {"more_results_available": True},
            "web": {
                "results": [
                    {"title": f"r{offset}-{i}", "url": f"https://ex.com/{offset}/{i}"}
                    for i in range(3)
                ]
            },
        }

    route = respx.get(BRAVE_ENDPOINT).mock(
        side_effect=lambda req: httpx.Response(200, json=page(int(req.url.params["offset"])))
    )
    conn = BraveConnector(make_settings(brave_api_key="k", max_results_per_connector=5), client)
    findings = await conn.search(query)
    assert len(findings) == 5
    assert route.call_count == 2


@respx.mock
async def test_brave_error_is_readable_and_hides_key(client, query):
    respx.get(BRAVE_ENDPOINT).mock(
        return_value=httpx.Response(
            401,
            json={
                "type": "ErrorResponse",
                "error": {"code": "SUBSCRIPTION_TOKEN_INVALID", "detail": "Invalid token"},
            },
        )
    )
    conn = BraveConnector(make_settings(brave_api_key="topsecret"), client)
    with pytest.raises(ConnectorError) as exc:
        await conn.search(query)
    assert "Brave Search" in str(exc.value)
    assert "Invalid token" in str(exc.value)
    assert "topsecret" not in str(exc.value)


# --------------------------------------------------------------------------- Google CSE

CSE_PAYLOAD = {
    "kind": "customsearch#search",
    "queries": {"request": [{"startIndex": 1}]},
    "items": [
        {
            "kind": "customsearch#result",
            "title": "Jeanne Dupont | Acme",
            "link": "https://news.example.fr/jeanne-dupont",
            "displayLink": "news.example.fr",
            "snippet": "Portrait de Jeanne Dupont...",
            "pagemap": {"metatags": [{"article:published_time": "2023-11-20T09:00:00+01:00"}]},
        },
        {"title": "Autre", "link": "https://autre.example.fr/", "snippet": None},
    ],
}


@respx.mock
async def test_google_cse_parses_results_and_hides_key_on_error(client, query):
    route = respx.get(GOOGLE_CSE_ENDPOINT).mock(return_value=httpx.Response(200, json=CSE_PAYLOAD))
    conn = GoogleCSEConnector(make_settings(google_cse_api_key="gk", google_cse_cx="cx1"), client)
    findings = await conn.search(query)
    params = route.calls.last.request.url.params
    assert params["key"] == "gk" and params["cx"] == "cx1"
    assert len(findings) == 2
    assert findings[0].published_at.year == 2023
    assert findings[0].attributes["site"] == "news.example.fr"
    assert findings[0].source.connector == "google_cse"

    route.mock(
        return_value=httpx.Response(
            403, json={"error": {"code": 403, "message": "This project does not have access"}}
        )
    )
    with pytest.raises(ConnectorError) as exc:
        await conn.search(query)
    assert "gk" not in str(exc.value).replace("Google", "")


# --------------------------------------------------------------------------- GNews


def gnews_payload(lang: str) -> dict:
    return {
        "totalArticles": 1,
        "articles": [
            {
                "id": f"id-{lang}",
                "title": f"Jeanne Dupont nommée ({lang})",
                "description": "Nomination chez Acme.",
                "content": "...",
                "url": f"https://journal-{lang}.example.com/article",
                "image": None,
                "publishedAt": "2025-01-15T07:00:00Z",
                "lang": lang,
                "source": {
                    "id": "s1",
                    "name": "Le Journal",
                    "url": "https://journal.example.com",
                    "country": "fr",
                },
            },
            {
                "id": "dup",
                "title": "Doublon",
                "url": "https://shared.example.com/a",
                "publishedAt": None,
                "source": {},
            },
        ],
    }


@respx.mock
async def test_gnews_queries_fr_then_en(client, query):
    route = respx.get(GNEWS_ENDPOINT).mock(
        side_effect=lambda req: httpx.Response(200, json=gnews_payload(req.url.params["lang"]))
    )
    conn = GNewsConnector(make_settings(gnews_api_key="gn"), client)
    findings = await conn.search(query)
    langs = [c.request.url.params["lang"] for c in route.calls]
    assert langs == ["fr", "en"]
    assert route.calls[0].request.url.params["q"] == '"Jeanne Dupont"'
    assert int(route.calls[0].request.url.params["max"]) <= 10
    assert len(findings) == 3  # le doublon n'apparaît qu'une fois
    f = findings[0]
    assert f.category == Category.NEWS
    assert f.published_at.year == 2025
    assert f.source.name == "GNews — Le Journal"
    assert f.attributes["lang"] == "fr"


@respx.mock
async def test_gnews_http_error(client, query):
    respx.get(GNEWS_ENDPOINT).mock(
        return_value=httpx.Response(403, json={"errors": ["You did not provide an API key."]})
    )
    conn = GNewsConnector(make_settings(gnews_api_key="gn"), client)
    with pytest.raises(ConnectorError, match="GNews"):
        await conn.search(query)


# --------------------------------------------------------------------------- NewsAPI

NEWSAPI_PAYLOAD = {
    "status": "ok",
    "totalResults": 2,
    "articles": [
        {
            "source": {"id": None, "name": "Les Échos"},
            "author": "A. Journaliste",
            "title": "Acme : Jeanne Dupont prend la tête",
            "description": "La dirigeante lyonnaise...",
            "url": "https://www.lesechos.example/acme-jeanne-dupont",
            "urlToImage": None,
            "publishedAt": "2024-09-10T12:00:00Z",
            "content": "...",
        },
        {
            "source": {"id": None, "name": "[Removed]"},
            "title": "[Removed]",
            "url": "https://removed.com",
            "publishedAt": "1970-01-01T00:00:00Z",
        },
    ],
}


@respx.mock
async def test_newsapi_parses_and_filters_removed(client, query):
    route = respx.get(NEWSAPI_ENDPOINT).mock(return_value=httpx.Response(200, json=NEWSAPI_PAYLOAD))
    conn = NewsAPIConnector(make_settings(newsapi_key="na"), client)
    findings = await conn.search(query)
    req = route.calls.last.request
    assert req.headers["X-Api-Key"] == "na"
    assert "apiKey" not in req.url.params
    assert len(findings) == 1
    assert findings[0].attributes["author"] == "A. Journaliste"
    assert findings[0].source.license == "© Les Échos"


@respx.mock
async def test_newsapi_error_payload(client, query):
    respx.get(NEWSAPI_ENDPOINT).mock(
        return_value=httpx.Response(
            401,
            json={"status": "error", "code": "apiKeyInvalid", "message": "Your API key is invalid"},
        )
    )
    conn = NewsAPIConnector(make_settings(newsapi_key="na"), client)
    with pytest.raises(ConnectorError, match="invalid"):
        await conn.search(query)


# --------------------------------------------------------------------------- Google News RSS

RSS_DESC = (
    '&lt;a href="https://news.google.com/rss/articles/CBMiAbc?oc=5"&gt;'
    "Jeanne Dupont élue présidente du club&lt;/a&gt;&amp;nbsp;&amp;nbsp;"
    '&lt;font color="#6f6f6f"&gt;Le Progrès&lt;/font&gt;'
)

RSS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<generator>NFE/5.0</generator><title>"Jeanne Dupont" - Google Actualités</title>
<link>https://news.google.com/search?q=%22Jeanne+Dupont%22&amp;hl=fr</link>
<language>fr</language>
<item>
  <title>Jeanne Dupont élue présidente du club - Le Progrès</title>
  <link>https://news.google.com/rss/articles/CBMiAbc?oc=5</link>
  <guid isPermaLink="false">CBMiAbc</guid>
  <pubDate>Mon, 03 Jun 2024 06:15:00 GMT</pubDate>
  <description>{desc}</description>
  <source url="https://www.leprogres.fr">Le Progrès</source>
</item>
<item>
  <title>Autre article - Ouest-France</title>
  <link>https://news.google.com/rss/articles/CBMiDef?oc=5</link>
  <pubDate>Tue, 04 Jun 2024 10:00:00 GMT</pubDate>
  <source url="https://www.ouest-france.fr">Ouest-France</source>
</item>
</channel></rss>""".replace("{desc}", RSS_DESC)


@respx.mock
async def test_google_news_rss(client, query):
    route = respx.get(GOOGLE_NEWS_RSS).mock(
        return_value=httpx.Response(200, text=RSS, headers={"content-type": "application/xml"})
    )
    conn = GoogleNewsRSSConnector(make_settings(), client)
    findings = await conn.search(query)
    params = route.calls.last.request.url.params
    assert params["hl"] == "fr" and params["ceid"] == "FR:fr"
    assert route.calls.last.request.headers["User-Agent"] == UA
    assert len(findings) == 2
    f = findings[0]
    assert f.title == "Jeanne Dupont élue présidente du club"
    assert f.summary is None
    assert f.published_at.day == 3 and f.published_at.tzinfo is not None
    assert f.attributes["outlet"] == "Le Progrès"
    assert f.source.name == "Google News (RSS) — Le Progrès"
    assert str(f.url).startswith("https://news.google.com/rss/articles/")


@respx.mock
async def test_google_news_rss_http_error(client, query):
    respx.get(GOOGLE_NEWS_RSS).mock(return_value=httpx.Response(503, text="down"))
    with pytest.raises(ConnectorError, match="HTTP 503"):
        await GoogleNewsRSSConnector(make_settings(), client).search(query)


# --------------------------------------------------------------------------- Wikipedia


def wiki_payload(lang: str) -> dict:
    return {
        "batchcomplete": True,
        "query": {
            "searchinfo": {"totalhits": 1},
            "search": [
                {
                    "ns": 0,
                    "title": "Jeanne Dupont (athlète)" if lang == "fr" else "Jeanne Dupont",
                    "pageid": 123 if lang == "fr" else 456,
                    "wordcount": 900,
                    "snippet": '<span class="searchmatch">Jeanne</span> '
                    '<span class="searchmatch">Dupont</span>, née en 1980',
                    "timestamp": "2024-02-01T10:00:00Z",
                }
            ],
        },
    }


@respx.mock
async def test_wikipedia_fr_then_en(client, query):
    fr = respx.get(wikipedia_api("fr")).mock(
        return_value=httpx.Response(200, json=wiki_payload("fr"))
    )
    en = respx.get(wikipedia_api("en")).mock(
        return_value=httpx.Response(200, json=wiki_payload("en"))
    )
    findings = await WikipediaConnector(make_settings(), client).search(query)
    assert fr.called and en.called
    assert fr.calls.last.request.url.params["srsearch"] == '"Jeanne Dupont"'
    assert len(findings) == 2
    f = findings[0]
    assert f.category == Category.ENCYCLOPEDIA
    assert str(f.url) == "https://fr.wikipedia.org/wiki/Jeanne_Dupont_(athl%C3%A8te)"
    assert f.summary == "Jeanne Dupont, née en 1980"
    assert f.source.license == "CC BY-SA 4.0"
    assert f.attributes["lang"] == "fr"


@respx.mock
async def test_wikipedia_stops_when_limit_reached(client, query):
    fr = respx.get(wikipedia_api("fr")).mock(
        return_value=httpx.Response(200, json=wiki_payload("fr"))
    )
    en = respx.get(wikipedia_api("en")).mock(
        return_value=httpx.Response(200, json=wiki_payload("en"))
    )
    conn = WikipediaConnector(make_settings(max_results_per_connector=1), client)
    findings = await conn.search(query)
    assert len(findings) == 1 and fr.called and not en.called


# --------------------------------------------------------------------------- Wikidata


def _claim(value, dtype="wikibase-entityid", rank="normal"):
    return {
        "mainsnak": {"snaktype": "value", "datavalue": {"value": value, "type": dtype}},
        "type": "statement",
        "rank": rank,
    }


def _item(qid):
    return _claim({"entity-type": "item", "numeric-id": int(qid[1:]), "id": qid})


WD_SEARCH = {
    "search": [
        {"id": "Q111", "label": "Jeanne Dupont", "description": "femme politique française"},
        {"id": "Q222", "label": "Jeanne Dupont", "description": "navire"},
    ],
    "success": 1,
}

WD_ENTITIES = {
    "entities": {
        "Q111": {
            "id": "Q111",
            "labels": {"fr": {"language": "fr", "value": "Jeanne Dupont"}},
            "descriptions": {"fr": {"language": "fr", "value": "femme politique française"}},
            "sitelinks": {
                "frwiki": {
                    "title": "Jeanne Dupont",
                    "url": "https://fr.wikipedia.org/wiki/Jeanne_Dupont",
                }
            },
            "claims": {
                "P31": [_item("Q5")],
                "P569": [
                    _claim(
                        {"time": "+1970-04-12T00:00:00Z", "precision": 11, "timezone": 0},
                        dtype="time",
                    )
                ],
                "P106": [_item("Q82955")],
                "P108": [_item("Q999")],
                "P27": [_item("Q142")],
                "P856": [_claim("https://jeannedupont.example.fr", dtype="string")],
                "P2002": [_claim("jdupont", dtype="string")],
                "P6634": [_claim("jeanne-dupont-123", dtype="string")],
                "P2037": [_claim("old-handle", dtype="string", rank="deprecated")],
            },
        },
        "Q222": {"id": "Q222", "labels": {}, "claims": {"P31": [_item("Q11446")]}},
    }
}

WD_LABELS = {
    "entities": {
        "Q82955": {"labels": {"fr": {"value": "personnalité politique"}}},
        "Q999": {"labels": {"en": {"value": "Acme Corp"}}},
        "Q142": {"labels": {"fr": {"value": "France"}}},
    }
}


@respx.mock
async def test_wikidata_humans_and_social_ids(client, query):
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.params
        if p["action"] == "wbsearchentities":
            return httpx.Response(200, json=WD_SEARCH)
        if "claims" in p["props"]:
            return httpx.Response(200, json=WD_ENTITIES)
        return httpx.Response(200, json=WD_LABELS)

    route = respx.get(WIKIDATA_API).mock(side_effect=handler)
    findings = await WikidataConnector(make_settings(), client).search(query)
    assert route.call_count == 3
    enc = [f for f in findings if f.category == Category.ENCYCLOPEDIA]
    social = [f for f in findings if f.category == Category.SOCIAL]
    assert len(enc) == 1  # le navire (non humain) est exclu
    a = enc[0].attributes
    assert a["wikidata_id"] == "Q111"
    assert a["birth_date"] == "1970-04-12"
    assert a["occupation"] == ["personnalité politique"]
    assert a["employer"] == ["Acme Corp"]
    assert a["nationality"] == ["France"]
    assert a["official_website"] == "https://jeannedupont.example.fr"
    assert a["x_id"] == "jdupont" and a["linkedin_id"] == "jeanne-dupont-123"
    assert "github_id" not in a  # déclaration dépréciée ignorée
    assert a["wikipedia_fr"] == "https://fr.wikipedia.org/wiki/Jeanne_Dupont"
    assert enc[0].source.license == "CC0"
    assert str(enc[0].url) == "https://www.wikidata.org/wiki/Q111"
    urls = {str(f.url) for f in social}
    assert urls == {"https://x.com/jdupont", "https://www.linkedin.com/in/jeanne-dupont-123"}
    assert all(f.source.license == "CC0" for f in social)
    assert {f.attributes["network"] for f in social} == {"x", "linkedin"}


@respx.mock
async def test_wikidata_no_result(client, query):
    route = respx.get(WIKIDATA_API).mock(return_value=httpx.Response(200, json={"search": []}))
    assert await WikidataConnector(make_settings(), client).search(query) == []
    assert route.call_count == 1


@respx.mock
async def test_wikidata_api_error(client, query):
    respx.get(WIKIDATA_API).mock(
        return_value=httpx.Response(200, json={"error": {"code": "x", "info": "bad request"}})
    )
    with pytest.raises(ConnectorError, match="bad request"):
        await WikidataConnector(make_settings(), client).search(query)


# --------------------------------------------------------------------------- GitHub

GH_SEARCH = {
    "total_count": 2,
    "incomplete_results": False,
    "items": [
        {
            "login": "jdupont",
            "id": 1,
            "html_url": "https://github.com/jdupont",
            "type": "User",
        },
        {"login": "jeanne-d", "id": 2, "html_url": "https://github.com/jeanne-d", "type": "User"},
    ],
}

GH_USER = {
    "login": "jdupont",
    "id": 1,
    "html_url": "https://github.com/jdupont",
    "type": "User",
    "name": "Jeanne Dupont",
    "company": "@acme",
    "blog": "https://jeanne.dev",
    "location": "Lyon, France",
    "bio": "Développeuse Python",
    "twitter_username": "jdupont",
    "public_repos": 42,
    "followers": 10,
    "created_at": "2012-01-01T00:00:00Z",
}


@respx.mock
async def test_github_search_and_details(client, query):
    search = respx.get(f"{GITHUB_API}/search/users").mock(
        return_value=httpx.Response(200, json=GH_SEARCH)
    )
    respx.get(f"{GITHUB_API}/users/jdupont").mock(return_value=httpx.Response(200, json=GH_USER))
    respx.get(f"{GITHUB_API}/users/jeanne-d").mock(
        return_value=httpx.Response(403, json={"message": "API rate limit exceeded"})
    )
    conn = GitHubConnector(make_settings(github_token="ghp_x"), client)
    findings = await conn.search(query)
    req = search.calls.last.request
    assert req.url.params["q"] == '"Jeanne Dupont" in:name'
    assert req.headers["Authorization"] == "Bearer ghp_x"
    assert req.headers["User-Agent"] == UA
    assert len(findings) == 2
    f = findings[0]
    assert f.category == Category.CODE
    assert f.title == "GitHub : Jeanne Dupont (@jdupont)"
    assert f.summary == "Développeuse Python"
    assert f.attributes["company"] == "@acme"
    assert f.attributes["location"] == "Lyon, France"
    assert f.attributes["twitter_username"] == "jdupont"
    assert f.attributes["details_fetched"] is True
    # le profil dont les détails ont échoué est conservé avec les données de recherche
    assert findings[1].attributes["details_fetched"] is False
    assert findings[1].title == "GitHub : @jeanne-d"


@respx.mock
async def test_github_without_token_and_rate_limited(client, query):
    route = respx.get(f"{GITHUB_API}/search/users").mock(
        return_value=httpx.Response(403, json={"message": "API rate limit exceeded"})
    )
    conn = GitHubConnector(make_settings(), client)
    with pytest.raises(ConnectorError, match="rate limit"):
        await conn.search(query)
    assert "Authorization" not in route.calls.last.request.headers


# --------------------------------------------------------------------------- Social profiles


@pytest.mark.parametrize(
    ("url", "network", "handle"),
    [
        ("https://fr.linkedin.com/in/jeanne-dupont-123", "linkedin", "jeanne-dupont-123"),
        ("https://x.com/jdupont", "x", "jdupont"),
        ("https://twitter.com/jdupont/status/1", "x", "jdupont"),
        ("https://www.instagram.com/jeanne.dupont/", "instagram", "jeanne.dupont"),
        ("https://www.facebook.com/jeanne.dupont.9", "facebook", "jeanne.dupont.9"),
        ("https://www.facebook.com/profile.php?id=100001", "facebook", "100001"),
        ("https://www.youtube.com/@JeanneDupont", "youtube", "@JeanneDupont"),
        ("https://www.tiktok.com/@jeannedupont", "tiktok", "@jeannedupont"),
        ("https://medium.com/@jdupont", "medium", "@jdupont"),
        ("https://jdupont.medium.com/mon-article", "medium", "jdupont"),
        ("https://www.malt.fr/profile/jeannedupont", "malt", "jeannedupont"),
        ("https://fr.viadeo.com/fr/profile/jeanne.dupont", "viadeo", "jeanne.dupont"),
        ("https://www.doctolib.fr/dentiste/lyon/jeanne-dupont", "doctolib", "jeanne-dupont"),
        (
            "https://www.societe.com/dirigeant/jeanne-dupont-123.html",
            "societe_com",
            "jeanne-dupont-123",
        ),
    ],
)
def test_classify_url(url, network, handle):
    net, h = classify_url(url)
    assert net.key == network
    assert h == handle


@pytest.mark.parametrize(
    "url",
    [
        "https://www.linkedin.com/posts/jeanne_activity-123",
        "https://x.com/search?q=jeanne",
        "https://www.instagram.com/p/ABC123/",
        "https://www.facebook.com/groups/123",
        "https://www.example.com/jeanne",
    ],
)
def test_classify_url_rejects_non_profiles(url):
    assert classify_url(url) is None


def test_site_queries_cover_all_networks(query):
    qs = build_site_queries(query)
    joined = " ".join(qs)
    for site in ("linkedin.com/in", "x.com", "instagram.com", "malt.fr", "societe.com/dirigeant"):
        assert f"site:{site}" in joined
    assert all(q.startswith('"Jeanne Dupont" (') for q in qs)


def _brave_social_page(req: httpx.Request) -> httpx.Response:
    q = req.url.params["q"]
    results = []
    if "linkedin.com/in" in q:
        results = [
            {
                "title": "Jeanne Dupont - Directrice - Acme | LinkedIn",
                "url": "https://fr.linkedin.com/in/jeanne-dupont-123",
                "description": "Lyon · Directrice chez Acme",
            },
            {"title": "Post", "url": "https://www.linkedin.com/posts/jeanne_activity-1"},
        ]
    elif "malt.fr" in q:
        results = [{"title": "Jeanne D. - Malt", "url": "https://www.malt.fr/profile/jeanned"}]
    return httpx.Response(200, json={"query": {}, "web": {"results": results}})


@respx.mock
async def test_social_profiles_via_brave(client, query):
    route = respx.get(BRAVE_ENDPOINT).mock(side_effect=_brave_social_page)
    cse = respx.get(GOOGLE_CSE_ENDPOINT)
    settings = make_settings(brave_api_key="b", google_cse_api_key="g", google_cse_cx="c")
    findings = await SocialProfilesConnector(settings, client).search(query)
    assert route.call_count == len(build_site_queries(query))
    assert not cse.called
    assert [f.attributes["network"] for f in findings] == ["linkedin", "malt"]
    li = findings[0]
    assert li.category == Category.SOCIAL
    assert li.attributes["handle"] == "jeanne-dupont-123"
    assert li.attributes["search_engine"] == "brave"
    assert li.summary == "Lyon · Directrice chez Acme"
    assert li.source.connector == "social_profiles"
    assert li.source.name == "LinkedIn via Brave Search"
    # seules les API des moteurs sont appelées : aucune page de profil n'est visitée
    assert all(c.request.url.host == "api.search.brave.com" for c in respx.calls)


@respx.mock
async def test_social_profiles_falls_back_to_google_cse(client, query):
    route = respx.get(GOOGLE_CSE_ENDPOINT).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "title": "Jeanne Dupont (@jdupont) • Instagram",
                        "link": "https://www.instagram.com/jdupont/",
                        "snippet": "1 200 abonnés",
                    }
                ]
            },
        )
    )
    settings = make_settings(google_cse_api_key="g", google_cse_cx="c")
    findings = await SocialProfilesConnector(settings, client).search(query)
    assert route.called
    assert len(findings) == 1  # dédupliqué malgré plusieurs requêtes
    assert findings[0].attributes == {
        "network": "instagram",
        "handle": "jdupont",
        "search_engine": "google_cse",
    }


@respx.mock
async def test_social_profiles_raises_when_all_queries_fail(client, query):
    respx.get(BRAVE_ENDPOINT).mock(return_value=httpx.Response(429, json={}))
    conn = SocialProfilesConnector(make_settings(brave_api_key="b"), client)
    with pytest.raises(ConnectorError, match="limite"):
        await conn.search(query)
