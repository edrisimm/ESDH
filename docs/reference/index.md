# Reference

Authoritative technical specifications. Everything here is taken from the source; where this section
and the code disagree, the code is right and the page is wrong.

| Page | Covers |
|---|---|
| [Gateway HTTP API](api.md) | Every endpoint: request headers, form fields, query parameters, response schemas, status codes |
| [Python SDK](sdk.md) | Every `cesdh` function and `CESDHClient` method, with signatures and return types |
| [RDF vocabulary](rdf-vocabulary.md) | Every predicate, named graph and namespace prefix. **Check here before writing SPARQL** |
| [Configuration](configuration.md) | Environment variables, ports, credentials, Docker service details, format detection |
| [CLI and Make](cli-and-make.md) | Make targets, the capability demo, runnable examples, toolbox scripts |
| [Errors](errors.md) | Status codes, exceptions, and the gateway messages worth recognising |
| [ScenarioManager](scenario-manager.md) | The CESDM toolbox API for deriving scenarios with tracked changes |

---

## Quick answers

**What is the gateway URL?** `http://localhost:8080`. Override with `CESDH_DATA_HUB_ENDPOINT`
before the first `import cesdh`.

**Why does every call need `repository`?** It is the tenant boundary; there is no default. See
[Repositories and branches](../concepts/repositories-and-branches.md).

**Which predicate holds the filename?** `energy:fileName`. `dcat:title` is a composed summary.

**Where is a file actually stored?** `{branch}/raw/{dataset_id}/{filename}`, inside the LakeFS
repository named after your project.

**Why does my SPARQL return nothing?** Most likely a predicate that does not exist - check
[RDF vocabulary](rdf-vocabulary.md#predicates-that-do-not-exist) - or a catalog subject not bound to
`?dataset`.

---

## Next steps

- [How-to guides](../how-to/index.md) - these APIs applied to tasks.
- [Concepts](../concepts/index.md) - why the API is shaped this way.
