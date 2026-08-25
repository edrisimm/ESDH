# Your first CESDM model in ESDH

This tutorial walks you through your first complete cycle on the platform: generating a sample energy model, uploading it, confirming it passes CESDM validation, verifying it is stored and catalogued, and searching for it. You will end up with a working local environment and a mental model of how all four layers fit together.

**Time**: ~30 minutes
**Background**: Python familiarity; no prior LakeFS, Fuseki, or SPARQL knowledge required.

---

## Prerequisites

- Docker Desktop ≥ 4.x (with Compose V2)
- Python ≥ 3.11
- This repository cloned locally

---

## Step 1: Start the Stack

From the repository root, first create the `.env` file that holds the LakeFS credentials. This is **required before the first boot**: `docker-compose.yml` reads these keys, and LakeFS auto-creates an admin user with exactly these values on first start:

```bash
cp .env.example .env
```

The defaults in `.env.example` work as-is for local development. Then start the stack:

```bash
docker-compose up --build
```

> If your system has `docker compose` (with a space, the V2 CLI plugin) instead of `docker-compose`, both work. Use whichever is available.

Docker builds the gateway, dashboard, and documentation images and starts all seven services (MinIO, LakeFS, Fuseki, Gateway, Ollama, Dashboard, Docs). The first build takes 3–6 minutes since Fuseki is compiled from source. Subsequent starts use cached layers and are fast.

Watch for this line in the gateway logs as it confirms the CESDM schema is ready:

```
INFO src.gateway.services.cesdm_store: CESDM schema loaded: 105 classes
```

And this line confirms LakeFS bootstrapped its admin and the gateway authenticated:

```
INFO src.gateway.services.lakefs_client: Authenticated with LakeFS as admin
```

The gateway does **not** create a LakeFS repository at startup - the platform is multi-repository native, so there is nothing to provision until the first upload names a project. Your first `cesdh.upload_raw(..., repository="my-project")` call autoprovisions both the LakeFS repository `my-project` and its dedicated MinIO bucket `my-project-bucket` on demand.

> **No setup wizard needed.** Because the credentials come from your `.env` and are injected via `LAKEFS_INSTALLATION_*`, LakeFS initializes itself on first boot as there is no manual step at <http://localhost:8000/setup>. LakeFS state is bind-mounted to the host directory `docker/lakefs/data/`, so the admin and your data survive `docker compose down`, `down -v`, and full container recreation. (MinIO does the same at `docker/minio/data/`; only Ollama's model cache is a Docker named volume.)

An `ollama-warmup` service pulls the NL-to-SPARQL model (~5 GB, cached in a named Docker volume so this only happens once) and loads it into memory automatically as part of `docker-compose up` - the gateway container will not report healthy until this finishes, so no manual pull step is needed. After it completes, NL-to-SPARQL queries via `GET /search` will use the local LLM.

---

## Step 2: Generate the Sample Model

The repository ships with a CESDM example script that produces a small but complete electricity system model. Run it:

```bash
cd cesdm/sweet-cosi-cesdm
pip install -r requirements.txt      # first time only
python3 examples/example_simple.py
```

This creates two YAML exports under `output/simple/cesdm/yaml/`: `simple_flat.yaml` (one top-level section per entity class - this is the file you'll upload next) and `simple_hierarchical.yaml` (representations nested under each asset). The model is a small multi-carrier energy system (3 electricity buses plus gas, heat, and hydrogen buses) with:
- 23 entity classes (`EnergySystemModel`, `EnergyCarrier`, `CarrierDomain`, `GeographicalRegion`, `ElectricalBus`, `GasBus`, `HeatBus`, `HydrogenBus`, `DemandUnit`, `ThermalGenerationUnit`, `HydroGenerationUnit`, `StorageUnit`, `Interconnector`, `ConversionUnit`, `ConversionPort`, plus the representation views `SinglePort.TopologyView`, `TwoPort.TopologyView`, `Demand.DispatchView`, `ThermalGenerationUnit.DispatchView`, `HydroGenerationUnit.DispatchView`, `Storage.DispatchView`, `Interconnector.PowerFlowView`, and `Conversion.DispatchView`)
- 44 entity instances in total

The script also prints `Model validated successfully.` that confirms the CESDM toolbox accepts the model before you even touch the platform.

Return to the repository root:

```bash
cd ../..
```

---

## Step 3: Install the Python SDK

The `cesdh` package lives inside this repository under `src/sdk/` and is installed from there in
editable mode. If you already followed [Getting Started](../getting-started/index.md#step-2-install-the-cesdh-package), skip to Step 4.

```bash
# from the repository root
python -m pip install -e ./src/sdk
```

Verify:

```python
import cesdh
```

No `sys.path` manipulation and no `PYTHONPATH` are needed - the editable install puts `cesdh` on
the path of whatever interpreter you installed it into.

---

## Step 4: Upload the Model

Every upload requires a target `repository` - the platform is multi-repository native, with one isolated LakeFS repository (and dedicated MinIO bucket) per project. Since this is the first call naming `my-project`, the gateway autoprovisions both on the fly:

```python
result = cesdh.upload_raw(
    file_path="cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml",
    owner="alice",
    repository="my-project",
    version="1.0",
    description="Tutorial: simple multi-carrier energy system",
)
```

Inspect the response:

```python
print(result["dataset_id"])        # e.g., dataset_a1b2c3d4e5f6
print(result["validation_status"]) # "passed"
print(result["entity_counts"])
# {'ElectricalBus': 3, 'EnergyCarrier': 6, 'DemandUnit': 2, 'ConversionUnit': 1, ...}
print(result["lakefs_uri"])
# lakefs://my-project/main/raw/dataset_a1b2c3d4e5f6/simple_flat.yaml
```

**Milestone**: `validation_status` is `"passed"` as the CESDM gate accepted every entity type and attribute. If you see `"validation_failed"`, `validation_hard_errors` lists the exact problems.

Key response fields:

| Field | What it means |
|---|---|
| `dataset_id` | Unique ID for this dataset across the platform |
| `lakefs_uri` | Immutable pointer to the versioned file in LakeFS |
| `lakefs_commit_id` | SHA of the LakeFS commit. Use this for reproducibility |
| `validation_status` | `"passed"`, `"warnings"`, or `"failed"` |
| `entity_counts` | How many entities per CESDM class were found |
| `checksum` | SHA-256 of the uploaded file |

---

## Step 5: Verify the File in LakeFS

Open the LakeFS UI: **http://localhost:8000**

1. Click the `my-project` repository (created automatically by Step 4's upload).
2. Select the `main` branch.
3. Navigate to `main / {dataset_id} / simple_flat.yaml`.

You should see the uploaded YAML file. LakeFS also shows the commit message:

```
ingest: dataset=dataset_a1b2c3d4e5f6 owner=alice format=yaml
```

---

## Step 6: Check the Knowledge Graph

The Fuseki service at port 3030 provides only a SPARQL API. As there is no web UI in the locally-built image, use the dashboard's embedded SPARQL console instead.

Open **http://localhost:8501** and select the **Query Console** tab. Paste this query and click **Run Query**:

```sparql
PREFIX dcat: <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title .
  }
}
```

You should see one row with your dataset URI and title. This confirms the metadata has been written to the DCAT catalog named graph.

The sidebar also shows a live **Total Catalog Triples** count. After uploading the sample model it should read above zero, which works a quick sanity check that Fuseki is populated.

---

## Step 7: Search via the SDK

```python
results = cesdh.search("find all datasets uploaded by alice", repository="my-project")
print(results["result_count"])      # 1
print(results["sparql_executed"])   # the SPARQL that ran
print(results["translation_method"])  # "llm" or "template"
```

`repository` is required here too - search results are always scoped to one project.

By default the stack routes NL queries to the local Ollama instance (`llama3.1:8b`). If the model has been pulled, `translation_method` will be `"llm"`. If Ollama is not yet ready, the gateway falls back to a keyword-based template: `translation_method` will be `"template"`. Either way the query executes.

You can also run SPARQL directly:

```python
sparql_result = cesdh.sparql("""
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat: <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset prov:wasAttributedTo energy:agent_alice ;
             dcat:title ?title .
  }
}
""", repository="my-project")
print(sparql_result["results"])
```

---

## Step 8: Explore the Dataset Dashboard

Open the Streamlit dashboard: **http://localhost:8501**

You should see your uploaded dataset in the **Datasets** tab. The **Entity Classes** tab shows a bar chart of CESDM classes across all ingested datasets. The **Scenarios** tab groups datasets by `energy:belongsToScenario`. It is useful once you start uploading models with scenario metadata.

The sidebar displays a **Total Catalog Triples** metric that refreshes on every page load, a live indicator that Fuseki is alive and populated.

The **Query Console** tab lets you run any SPARQL SELECT query against the catalog without leaving the dashboard. Queries are routed through the gateway's `/search/sparql` endpoint, so the same repository scoping and safety checks apply. HTTP error responses (e.g. rejected unsafe queries) are shown verbatim in a red banner.

The dashboard queries Fuseki exclusively via `POST /search/sparql` on the gateway. It shows exactly what is in the catalog graph, no more.

---

## Step 9: Download Back to a DataFrame

You can download any dataset you know the ID, whether you just uploaded it or found it through search.

**From the upload result** (the `result` variable from Step 4):

```python
df = cesdh.download_to_dataframe(result["dataset_id"], "my-project", file_type="yaml")
print(df.head())
```

**From a search result** (the `results` variable from Step 7):

`search()` returns rows where the `dataset` field is a full RDF IRI, for example `http://energy.ethz.ch/schema#dataset_a1b2c3d4e5f6`. Extract the bare ID by splitting on `#`:

```python
dataset_iri = results["results"][0]["dataset"]
dataset_id = dataset_iri.split("#")[-1]      # "dataset_a1b2c3d4e5f6"
df = cesdh.download_to_dataframe(dataset_id, "my-project", file_type="yaml")
print(df.head())
```

In both cases the SDK resolves the dataset's `lakefs_uri` from Fuseki, fetches the file from LakeFS, and parses it into a flat DataFrame with columns `entity_id`, `class`, and one column per attribute.

---

## What You've Learned

- **Upload flow**: file → gateway validates with CESDM → uploads to LakeFS → writes DCAT+PROV-O triples to Fuseki
- **CESDM is the validation gate**: `validation_status: "passed"` means the model conforms to the energy domain schema
- **LakeFS provides versioning**: every upload is a commit with a stable SHA
- **Fuseki is the index**: SPARQL queries answer "find" questions across all datasets
- **Ollama powers NL search**: `GET /search` translates natural language to SPARQL via a local `llama3.1:8b` model
- **The Dashboard gives a visual overview**: <http://localhost:8501> shows the catalog, entity classes, and scenarios; the embedded SPARQL console replaces the need for a separate Fuseki UI
- **Fuseki has no web UI**: the locally-built image exposes a SPARQL API only. Use the dashboard console or the gateway's `/search/sparql` endpoint
- **Documentation lives at :8008**: <http://localhost:8008> serves the full Diátaxis docs via MkDocs-Material with live reload
- **The SDK abstracts all of this**: one `cesdh.upload_raw()` call; one `cesdh.download_to_dataframe()` call

---

## Next Steps

- Upload a real model from your project: see [How to Manage Large Files](../how-to/work-with-large-files.md)
- Create a scenario branch and iterate: see [How to Version and Branch](../how-to/version-and-branch.md)
- Trace provenance across datasets: see [How to Track Lineage](../how-to/track-lineage.md)
- Look up every endpoint and SDK method: see [API and SDK Reference](../reference/api.md)
- Set up project isolation with multiple repositories: see [Repositories and branches](../concepts/repositories-and-branches.md) and [Storage and metadata topology](../concepts/storage-and-metadata.md)
