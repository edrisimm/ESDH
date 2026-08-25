"""Unit tests for src/gateway/services/nl_to_sparql.py - no Docker required."""

import asyncio

# ---------------------------------------------------------------------------
# _ensure_prefixes
# ---------------------------------------------------------------------------


def test_ensure_prefixes_adds_when_missing():
    from src.gateway.services.nl_to_sparql import _ensure_prefixes

    sparql = "SELECT ?d WHERE { GRAPH <http://example.org/> { ?d a dcat:Dataset } }"
    result = _ensure_prefixes(sparql)
    assert "PREFIX dcat:" in result
    assert "PREFIX energy:" in result
    assert "PREFIX prov:" in result


def test_ensure_prefixes_leaves_existing():
    from src.gateway.services.nl_to_sparql import _ensure_prefixes

    sparql = "PREFIX dcat: <http://www.w3.org/ns/dcat#>\nSELECT ?d WHERE { ?d a dcat:Dataset }"
    result = _ensure_prefixes(sparql)
    assert result.count("PREFIX dcat:") == 1


def test_ensure_prefixes_case_insensitive():
    from src.gateway.services.nl_to_sparql import _ensure_prefixes

    sparql = "prefix dcat: <http://www.w3.org/ns/dcat#>\nSELECT ?d WHERE { ?d a dcat:Dataset }"
    result = _ensure_prefixes(sparql)
    assert result.count("prefix dcat:") == 1


# ---------------------------------------------------------------------------
# _ensure_limit
# ---------------------------------------------------------------------------


def test_ensure_limit_adds_when_missing():
    from src.gateway.services.nl_to_sparql import _ensure_limit

    sparql = "SELECT ?d WHERE { ?d a dcat:Dataset }"
    result = _ensure_limit(sparql)
    assert "LIMIT 100" in result


def test_ensure_limit_respects_custom_value():
    from src.gateway.services.nl_to_sparql import _ensure_limit

    sparql = "SELECT ?d WHERE { ?d a dcat:Dataset }"
    result = _ensure_limit(sparql, limit=25)
    assert "LIMIT 25" in result


def test_ensure_limit_leaves_existing():
    from src.gateway.services.nl_to_sparql import _ensure_limit

    sparql = "SELECT ?d WHERE { ?d a dcat:Dataset } LIMIT 50"
    result = _ensure_limit(sparql)
    assert result.count("LIMIT") == 1
    assert "LIMIT 50" in result


def test_ensure_limit_case_insensitive_existing():
    from src.gateway.services.nl_to_sparql import _ensure_limit

    sparql = "SELECT ?d WHERE { ?d a dcat:Dataset } limit 10"
    result = _ensure_limit(sparql)
    assert result.count("limit") == 1


# ---------------------------------------------------------------------------
# is_safe_sparql
# ---------------------------------------------------------------------------


def test_is_safe_sparql_allows_select():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert is_safe_sparql("SELECT ?d WHERE { ?d a dcat:Dataset } LIMIT 10")


def test_is_safe_sparql_allows_ask():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert is_safe_sparql("ASK { <http://example.org/ds1> a dcat:Dataset }")


def test_is_safe_sparql_rejects_insert():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert not is_safe_sparql("INSERT DATA { <http://example.org/x> a dcat:Dataset }")


def test_is_safe_sparql_rejects_delete():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert not is_safe_sparql("DELETE WHERE { ?s ?p ?o }")


def test_is_safe_sparql_rejects_drop():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert not is_safe_sparql("DROP GRAPH <http://example.org/catalog>")


def test_is_safe_sparql_rejects_create():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert not is_safe_sparql("CREATE GRAPH <http://example.org/new>")


def test_is_safe_sparql_rejects_case_insensitive():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert not is_safe_sparql("insert data { <http://example.org/x> a dcat:Dataset }")


def test_is_safe_sparql_rejects_service():
    from src.gateway.services.nl_to_sparql import is_safe_sparql

    assert not is_safe_sparql(
        "SELECT ?s WHERE { SERVICE <http://evil.example.org/> { ?s ?p ?o } }"
    )


# ---------------------------------------------------------------------------
# translate (template path - no API key needed)
# ---------------------------------------------------------------------------


def test_translate_template_returns_sparql_and_method(monkeypatch):
    from src.gateway.services import nl_to_sparql as mod

    monkeypatch.setattr(mod.settings, "openai_api_key", None)
    sparql, method = asyncio.run(mod.translate("find all datasets uploaded by alice"))
    assert method == "template"
    assert "SELECT" in sparql
    assert "LIMIT" in sparql


def test_translate_template_respects_limit(monkeypatch):
    from src.gateway.services import nl_to_sparql as mod

    monkeypatch.setattr(mod.settings, "openai_api_key", None)
    sparql, _ = asyncio.run(
        mod.translate("find all datasets uploaded by alice", limit=42)
    )
    assert "LIMIT 42" in sparql


def test_translate_template_safe(monkeypatch):
    from src.gateway.services import nl_to_sparql as mod

    monkeypatch.setattr(mod.settings, "openai_api_key", None)
    sparql, _ = asyncio.run(mod.translate("anything"))
    assert mod.is_safe_sparql(sparql)
