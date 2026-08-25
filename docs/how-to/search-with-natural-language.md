# Search with natural language

This guide shows how to query the platform's knowledge graph using plain English via `cesdh.search()`, and how to fall back to direct SPARQL when you need precise control.

---

## Prerequisites

- Docker Compose stack running (`docker compose up`)
- SDK client initialised (see [Getting Started](../getting-started/index.md))
- At least one dataset uploaded to the platform

---

## Natural language search

Pass any plain-English question to `cesdh.search()`. The platform translates it to SPARQL, runs it against Fuseki, and returns matching datasets.

```python
import cesdh

results = cesdh.search("find all 2030 scenarios with offshore wind", repository="project-alpha")
for r in results.get("results", []):
    print(r["dataset_id"], r.get("filename"), r.get("branch"))
```

**`limit` parameter**: controls the maximum number of results returned (default `10`):

```python
results = cesdh.search("show me all baseline scenarios on the main branch", repository="project-alpha", limit=25)
```

**`timeout` parameter**: seconds to wait for Ollama/OpenAI to respond (default `60`):

```python
results = cesdh.search("all datasets owned by alice", repository="project-alpha", timeout=120)
```

---

## How the translation works

1. The gateway sends your question to a local Ollama instance (`llama3.1:8b` by default) with a system prompt that includes the platform's SPARQL prefixes and key predicates.
2. The model returns a SPARQL `SELECT` query.
3. The gateway injects any missing `PREFIX` declarations and enforces a `LIMIT` clause automatically.
4. A safety blocklist rejects any query containing `INSERT`, `DELETE`, `DROP`, `CLEAR`, `CREATE`, or `LOAD` and only read operations can be generated this way.
5. The validated query runs against the Fuseki read endpoint.

---

## Fallback: direct SPARQL

If you need exact results, e.g. filtering by branch, entity class, date range, or provenance, use `cesdh.sparql()` directly:

```python
sparql = """
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?filename ?branch WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset dcat:title ?filename ;
             energy:lakefsBranch ?branch ;
             energy:validationStatus "passed" .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }
  }
}
ORDER BY DESC(?dataset)
LIMIT 20
"""

results = cesdh.sparql(sparql, repository="project-alpha")
for r in results.get("results", []):
    print(r["filename"], r["branch"])
```

---

## Switching from Ollama to OpenAI

By default the gateway uses a local Ollama instance. To use OpenAI instead, set the following in your `.env` file (or `docker-compose.yml` environment block) and rebuild:

```
OPENAI_API_KEY=sk-...
LLM_BASE_URL=
```

Leaving `LLM_BASE_URL` empty tells the gateway to fall back to the OpenAI client. No code changes are needed.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `500 Internal Server Error` on `cesdh.search()` | Ollama model not loaded | The `ollama-warmup` Compose service pulls and loads the model before the gateway starts, so this should not occur after a normal `docker compose up`. If it does, check `docker logs dlm-ollama-warmup`, or re-run `docker exec dlm-ollama ollama pull llama3.1:8b` manually |
| Empty results for a valid question | NL translation missed key predicates | Use `cesdh.sparql()` with an explicit query |
| Very slow response | Model cold-start (e.g. evicted from memory after being idle) | The gateway's LLM client waits up to 120 s for a cold load; allow it to complete on the first affected call, subsequent calls are faster |
| Results include superseded datasets | SPARQL query missing `FILTER NOT EXISTS` | Add `FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }` |

---

> **Go Deeper**
>
> - [Reference: API & SDK](../reference/api.md#get-search): full `search()` and `sparql()` method signatures.
> - [Capability: Cross-Dataset Semantic Searching](../concepts/capabilities/semantic-search.md): architecture overview of the named-graph knowledge graph.
> - [User Guide: Querying into DataFrames](query-into-dataframes.md): SPARQL-to-DataFrame cookbook patterns.
