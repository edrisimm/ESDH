# Getting Started

From a fresh clone to a dataset you uploaded, found and retrieved. **About 15 minutes**, most of it
waiting for the first Docker build.

**You will end up with:** a running local stack, the `cesdh` package installed, and one file
uploaded, catalogued and downloaded back.

---

## Requirements

| Requirement | Minimum |
|---|---|
| Docker Desktop | 4.x with Compose V2 |
| Python | 3.11 (the SDK itself declares `>=3.9`) |
| Free disk | ~8 GB |
| This repository | cloned locally |

Everything runs on your machine. Natural-language search uses a local Ollama model, not a hosted
API, unless you deliberately switch to OpenAI.

---

## Step 1 - Start the stack

All commands run **from the repository root**.

`.env` holds the LakeFS credentials and must exist before the first boot - Compose reads it to
auto-bootstrap the admin account, so there is no setup wizard. The defaults are fine locally:

```bash
cp .env.example .env
make up
```

`make up` builds, starts the stack detached, polls `GET /health` until the gateway answers, then
prints the endpoint map. Plain `docker compose up --build` does the same without the wait loop.

**First build takes 3–6 minutes** - Fuseki is compiled locally, and an `ollama-warmup` service
pulls the ~5 GB language model and loads it into memory before the gateway is allowed to start.
Both are one-time; later starts are fast.

### Confirm it is ready

```bash
curl http://localhost:8080/health
```

```json
{"status": "ok", "cesdm_classes_loaded": 105}
```

`cesdm_classes_loaded: 105` means the CESDM schema parsed correctly. A zero, or no response at all,
means something failed at startup - see [First-run problems](first-run-problems.md).

The gateway does **not** create any storage at startup. Nothing is provisioned until your first
upload names a project.

---

## Step 2 - Install the `cesdh` package

`cesdh` is the Python client - **C**ommon **E**nergy **S**ystems **D**ata **H**ub, matching the
naming of **CESDM**, the Common Energy Systems Data Model it validates against. It lives in this
repository under `src/sdk/` and is installed in editable mode, so it stays in sync with the code.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip        # pip < 21.3 cannot install from pyproject.toml
python -m pip install -e ./src/sdk
```

> **Use `python -m pip`, not `pip` or `pip3`.** On macOS `pip3` often resolves to the system Python
> even inside an activated virtual environment. `python -m pip` guarantees the active interpreter
> does the install.

This installs `cesdh` and its dependencies (`pandas`, `h5py`, `requests`) as a real site-package,
so `import cesdh` works from any script or notebook in that environment - no `sys.path` juggling,
no `PYTHONPATH`.

Verify:

```python
import cesdh
```

To point at a gateway other than `http://localhost:8080`, set `CESDH_DATA_HUB_ENDPOINT` **before**
the first import - the SDK resolves it once, at import time:

```bash
export CESDH_DATA_HUB_ENDPOINT=https://nas.yourorg.ch/cesdh
```

---

## Step 3 - Pick a project name

Every call to the platform requires a `repository` - your project. There is **no default**.

A repository is the isolation boundary: it gets its own LakeFS repository and its own dedicated
MinIO bucket, created automatically the first time you use the name. A caller scoped to one project
cannot download another's files, even holding a valid `dataset_id`.

> **Scope note.** This separates projects reliably in ordinary use, and file *contents* are firmly
> protected. It is not currently a defence against a caller deliberately writing a query to read
> another project's *metadata* - see
> [the limitation note](../concepts/capabilities/semantic-search.md#known-limitation-catalog-metadata-is-not-fully-isolated).

Pick one name and reuse it. It must be lowercase alphanumeric with hyphens, 1–63 characters
(`my-project`, `project-alpha`). Omitting `repository` raises `TypeError`; a blank string raises
`ValueError`.

Read more: [Repositories and branches](../concepts/repositories-and-branches.md).

---

## Step 4 - Upload your first dataset

```python
import cesdh

result = cesdh.upload_raw(
    "my_data.csv",
    owner="your-name",                 # no spaces - it becomes a PROV agent IRI
    repository="my-project",           # created automatically on this first call
    description="My first upload",
    force_tier="generic",              # raw data, not a CESDM model - skip schema validation
)

print(result["status"])                # "success"
print(result["dataset_id"])            # dataset_ab12cd34ef56 - your permanent handle
print(result["lakefs_uri"])            # lakefs://my-project/main/raw/dataset_.../my_data.csv
```

What happened: the file was fingerprinted, stored as an immutable LakeFS commit, checksummed, and
registered in the knowledge graph - in one call, with no credentials of your own.

**`force_tier="generic"` matters for raw data.** Without it the gateway tries to fingerprint your
CSV as a CESDM model and may reject it for failing a schema it was never meant to satisfy. Drop the
argument when you are uploading an actual CESDM model. See
[Fix a tier misclassification](../how-to/fix-tier-misclassification.md).

> **A rejected upload still returns HTTP 201.** Validation failure is a normal outcome reported in
> the body, not an exception. Check `result["status"] != "validation_failed"` rather than assuming
> success, and read `result["validation_hard_errors"]` when it is.

---

## Step 5 - Verify it is in the catalog

```python
found = cesdh.sparql("""
    PREFIX dcat:    <http://www.w3.org/ns/dcat#>
    PREFIX dcterms: <http://purl.org/dc/terms/>
    PREFIX energy:  <http://energy.ethz.ch/schema#>
    SELECT ?dataset_id ?filename WHERE {
      GRAPH <http://energy.ethz.ch/graph/catalog> {
        ?dataset a dcat:Dataset ;
                 dcterms:identifier ?dataset_id ;
                 energy:fileName ?filename .
      }
    } LIMIT 5
""", repository="my-project")

for row in found["results"]:
    print(row["dataset_id"], row["filename"])
```

You should see your file. Three rules will save you the three most common first SPARQL errors:

- **`results` is already a flat list** of `{column: value}` dicts. The gateway unpacks the SPARQL
  bindings for you - there is no `["bindings"]` level and no `["value"]` level.
- **Declare every prefix you use.** Apache Jena Fuseki injects no defaults, so an undeclared prefix
  is an error, not a guess.
- **Name your catalog subject `?dataset`.** The gateway splices
  `?dataset energy:inRepository "my-project"` into every catalog `GRAPH` block to enforce project
  isolation. Bind anything else and that pattern becomes a free variable that cross-joins every
  dataset in the project.

Note `energy:fileName` - not `dcat:title`. `dcat:title` is a composed human-readable summary
(`my_data.csv · DemandUnit(5) (Switzerland; 2040)`); the verbatim filename lives in
`energy:fileName`. Full predicate list: [RDF Vocabulary](../reference/rdf-vocabulary.md).

---

## Step 6 - Get it back

```python
df = cesdh.download_to_dataframe(result["dataset_id"], "my-project")
print(df.head())
```

The SDK resolves the storage location from the catalog, streams the file through the gateway, and
parses it. **You never need LakeFS or MinIO credentials** - the gateway holds them.

For files too large to sit in memory, stream to disk instead:

```python
cesdh.download_to_file(result["dataset_id"], "local_copy.csv", "my-project")
```

---

## You now have

- A running stack: gateway, LakeFS, MinIO, Fuseki, Ollama, dashboard, docs.
- `cesdh` installed and pointing at it.
- One dataset, permanently addressable by `dataset_id`, checksummed and catalogued.
- A project (`my-project`) with its own isolated repository and bucket.

Open the dashboard at <http://localhost:8501> to see your upload in the **Catalog** tab.

---

## Next steps

- **[Your first upload, end to end](your-first-upload.md)** - the same ground as a runnable script, plus the four examples that build on it.
- **[First-run problems](first-run-problems.md)** - if any step above did not behave.
- **[Concepts](../concepts/index.md)** - what a repository, branch, tier and scenario actually are.
- **[Tutorials](../tutorials/index.md)** - pick the one that matches your work.
- **[Operate the stack](../how-to/operate-the-stack.md)** - start, stop, reset, inspect.
