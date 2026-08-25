"""
Repository-aware RDF URI utilities for the unified Fuseki knowledge graph.

Multi-repository URI schema
----------------------------
Every dataset is indexed under a repository-scoped IRI:
  <http://energy.ethz.ch/resource/repository/{repository_name}/dataset/{dataset_id}>

The catalog graph node (energy:{dataset_id}) carries an energy:inRepository
predicate so cross-project SPARQL queries filter by project context without
restructuring the catalog namespace. Every ingestion path supplies the
repository argument to build_dataset_sparql() — it is a required parameter.

Content-graph isolation
------------------------
The shared catalog graph is the only graph queryable across the whole
platform; every OTHER named graph this system writes into (per-dataset
system graphs, per-scenario graphs) is self-stamped at write time with
``<graph_iri> energy:inRepository "{repo}"`` on the graph's own IRI (see
``rdf_builder._build_scenario_graph`` and
``ingestion.cesdm_yaml_to_ttl.shred_to_graphs``). ``inject_repo_filter()``
relies on that stamp to scope ``GRAPH <...>`` / ``GRAPH ?var`` blocks that
are not the catalog graph — a query can therefore never read another
project's content by naming or discovering its graph IRI directly.
"""

from __future__ import annotations

import re

from src.gateway.services.rdf_builder import (
    GRAPH_CATALOG,
    NS_ENERGY,
    _esc,
    build_dataset_sparql,
    build_inrepository_filter,
    build_repo_aware_uri,
)

__all__ = [
    "build_repo_aware_uri",
    "build_inrepository_filter",
    "build_dataset_sparql",
    "repo_dataset_graph_uri",
    "inject_repo_filter",
    "UnscopableQueryError",
]

NS_RESOURCE_BASE = "http://energy.ethz.ch/resource/repository"

# Matches `GRAPH <uri>` or `GRAPH ?var` immediately followed by its opening brace.
# SPARQL keywords are case-insensitive.
_GRAPH_RE = re.compile(r"GRAPH\s+(<[^>]+>|\?[A-Za-z_][A-Za-z0-9_]*)\s*\{", re.IGNORECASE)

_CATALOG_MARKER = f"<{GRAPH_CATALOG}>"

# Every injected triple pattern below uses the `energy:` prefix — matches this
# to confirm the query already declares it before deciding whether to add it.
_ENERGY_PREFIX_RE = re.compile(r"PREFIX\s+energy:\s*<", re.IGNORECASE)


class UnscopableQueryError(ValueError):
    """Raised when a SPARQL query body cannot be safely restricted to one repository."""


def repo_dataset_graph_uri(repository: str, dataset_id: str) -> str:
    """Return the isolated named graph URI for a dataset within a repository."""
    return (
        f"http://energy.ethz.ch/graph/repository/{_esc(repository)}"
        f"/dataset/{_esc(dataset_id)}"
    )


def _matching_close_brace(text: str, open_brace_idx: int) -> int:
    """Return the index of the `}` that closes the `{` at open_brace_idx, honoring nesting."""
    depth = 0
    for i in range(open_brace_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    raise UnscopableQueryError("Unbalanced braces in SPARQL query body")


def _needs_terminator(text: str, before_idx: int) -> bool:
    """Whether a `.` must precede a triple pattern spliced in at before_idx.

    Consecutive triple patterns in a block must be `.`-separated, but a
    block's final (or only) triple is valid SPARQL without a trailing `.`
    (e.g. `{ ?s ?p ?o }`). Splicing a new triple directly after that one
    without adding the missing separator merges the two into a single
    malformed pattern. An empty block (nothing precedes the injection
    point) or content that already ends with `.` needs no separator —
    everything else does.
    """
    preceding = text[:before_idx].rstrip()
    return bool(preceding) and not preceding.endswith((".", "{"))


def inject_repo_filter(sparql_where_body: str, repository: str) -> str:
    """Inject a mandatory, unbypassable energy:inRepository restriction.

    Every ``GRAPH <...>`` / ``GRAPH ?var`` block in the query is located (correct
    nested-brace matching, not a naive first-``}`` search) and scoped:

    - A block naming the shared catalog graph gets a row-level restriction
      (``?dataset energy:inRepository "{repo}" .``), since that graph holds every
      project's datasets side by side.
    - Every other block (literal graph IRI or a variable that may bind to any
      named graph) gets a self-referential restriction on the graph's own IRI
      (``<iri-or-var> energy:inRepository "{repo}" .``), which only matches
      because every non-catalog graph this platform writes is stamped with that
      same predicate on its own graph IRI at write time.

    Raises UnscopableQueryError if the body contains no GRAPH clause at all (such
    a query targets the default graph, which carries no repository stamp and
    therefore cannot be safely scoped) or contains unbalanced braces.
    """
    matches = list(_GRAPH_RE.finditer(sparql_where_body))
    if not matches:
        raise UnscopableQueryError(
            "Query has no GRAPH <...> clause — it cannot be scoped to a single "
            "repository. Wrap all triple patterns in an explicit GRAPH block."
        )

    result = sparql_where_body
    # Process back-to-front so earlier match offsets stay valid after each insert.
    for m in reversed(matches):
        graph_ref = m.group(1)
        close_idx = _matching_close_brace(result, m.end() - 1)
        if graph_ref == _CATALOG_MARKER:
            inject = f'    {build_inrepository_filter(repository)}\n'
        else:
            inject = f'    {graph_ref} energy:inRepository "{_esc(repository)}" .\n'
        if _needs_terminator(result, close_idx):
            inject = f'.\n{inject}'
        result = result[:close_idx] + inject + result[close_idx:]

    # Every branch above injects an `energy:`-prefixed triple pattern, even into
    # queries that otherwise have no reason to reference that namespace (e.g. a
    # bare `{ ?s ?p ?o }` catalog count). Guarantee the precondition here rather
    # than relying on every caller to declare it — an undeclared prefix is a
    # Fuseki 400 (surfaced to callers as a gateway 503), not a silent no-op.
    if not _ENERGY_PREFIX_RE.search(result):
        result = f"PREFIX energy: <{NS_ENERGY}>\n{result}"
    return result
