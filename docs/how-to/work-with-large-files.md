# Work with large files

Upload and retrieve network models larger than 50 MB - multi-GB PyPSA HDF5 archives, TYNDP Data
Package ZIPs - without hitting memory limits or timeouts.

---

## How the gateway handles file size

The gateway **never reads the entire upload into memory**. It uses `shutil.copyfileobj` to stream the file directly to a temporary file on disk, then hands it to the uploader.

For the LakeFS upload, the S3 client uses boto3's `TransferConfig`:

- Files **< 50 MB**: single PUT request
- Files **≥ 50 MB**: automatic S3 multipart upload (50 MB chunks)

The 50 MB threshold is configurable via the `MULTIPART_THRESHOLD_MB` environment variable.

---

## Adjust the multipart threshold

Set `MULTIPART_THRESHOLD_MB` in `docker-compose.yml` under the `gateway` service:

```yaml
environment:
  MULTIPART_THRESHOLD_MB: "200"   # use 200 MB chunks instead of 50 MB
```

Or create a `.env` file at the project root:

```
MULTIPART_THRESHOLD_MB=200
```

Restart the gateway after changing this value: `docker compose restart gateway`.

---

## Upload a large YAML or JSON model with curl

Add `--max-time` to avoid curl's default 30-second timeout:

```bash
curl -X POST http://localhost:8080/ingress/upload \
  -H "X-CESDH-Repository: project-alpha" \
  -F "file=@/path/to/large_model.yaml" \
  -F "owner=team_A" \
  -F "version=2.0" \
  -F "description=Full Swiss transmission network" \
  --max-time 600
```

---

## Upload with the SDK

```python
import cesdh

result = cesdh.upload_raw(
    file_path="/data/large_network.yaml",
    owner="team_A",
    repository="project-alpha",
    version="2.0",
    branch="scenario_ch_2040",
    description="Full Swiss transmission network",
)
print(result["lakefs_uri"])
print(result["lakefs_commit_id"])
```

---

## Upload HDF5 time-series files

HDF5 files contain timeseries data, not CESDM entity models. The validator inspects them structurally using `h5py`: it checks that top-level group names match known CESDM entity class names (e.g., `ElectricalBus`, `DemandUnit`, `StorageUnit`). The file is **not** imported into the in-memory CESDM model.

The expected HDF5 structure (as produced by `tools/import_pypsa_nc.py`):

```
timeseries.h5
├── DemandUnit/
│   └── LOAD_node1/
│       └── p_set          (1D array, shape T)
├── SolarGenerationUnit/
│   └── GEN_solar_CH/
│       └── p_max_pu       (1D array, shape T)
└── time/
    └── index              (ISO timestamp strings)
```

Upload:

```bash
curl -X POST http://localhost:8080/ingress/upload \
  -H "X-CESDH-Repository: project-alpha" \
  -F "file=@/data/timeseries.h5" \
  -F "owner=team_B" \
  -F "version=1.0" \
  --max-time 3600
```

The gateway catalogs the file with `dcat:format "hdf5"` and `dcat:mediaType "application/x-hdf5"`. Validation is structural only; `validation_status` will be `"passed"` if all top-level groups are recognised CESDM class names.

**Semantic representation in Fuseki:** HDF5 files receive *stub shredding*, that is, the gateway writes only `rdf:type` and `fdb:belongsTo` membership triples for each top-level group into the isolated dataset graph `http://energy.ethz.ch/graph/dataset/{dataset_id}`. Attribute-level triples (timeseries values) are not written; a single HDF5 grid can contain tens of millions of data points that have no useful SPARQL query semantics. Entity class names and counts remain discoverable via the catalog graph regardless.

---

## Upload directly to LakeFS (for very large files)

If the file is too large for the gateway's HTTP timeout, upload it directly to LakeFS via boto3 and separately register it in Fuseki.

```python
import os, boto3
from botocore.config import Config
from boto3.s3.transfer import TransferConfig

s3 = boto3.client(
    "s3",
    endpoint_url="http://localhost:8000",          # LakeFS S3 gateway
    aws_access_key_id=os.environ["LAKEFS_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["LAKEFS_SECRET_ACCESS_KEY"],
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
    ),
)

dataset_id = "dataset_mymanualupload"
repository = "project-alpha"                        # your project's dedicated LakeFS repo
branch = "main"
filename = "huge_model.h5"

s3.upload_file(
    "/data/huge_model.h5",
    repository,                                     # LakeFS repo name
    f"{branch}/raw/{dataset_id}/{filename}",       # key format: the raw/ tier is mandatory
    Config=TransferConfig(
        multipart_threshold=200 * 1024 * 1024,
        multipart_chunksize=200 * 1024 * 1024,
    ),
)
```

> **Note**: Use LakeFS credentials (`LAKEFS_ACCESS_KEY_ID` / `LAKEFS_SECRET_ACCESS_KEY`), **not** MinIO credentials. They are separate credential systems; MinIO credentials will cause authentication errors against the LakeFS S3 gateway.

After the direct upload, commit via the LakeFS REST API:

```bash
curl -X POST \
  "http://localhost:8000/api/v1/repositories/project-alpha/branches/main/commits" \
  -H "Content-Type: application/json" \
  -u "$LAKEFS_ACCESS_KEY_ID:$LAKEFS_SECRET_ACCESS_KEY" \
  -d '{"message": "manual upload: huge_model.h5"}'
```

---

## Upload a Frictionless Data Package (ZIP)

A Data Package ZIP (produced by `model.export_datapackage()`) contains per-class CSVs and a `datapackage.json` manifest. Upload it as a `.zip` file:

```bash
curl -X POST http://localhost:8080/ingress/upload \
  -H "X-CESDH-Repository: project-alpha" \
  -F "file=@/data/export.zip" \
  -F "owner=team_C" \
  -F "version=3.0" \
  --max-time 300
```

The validator detects the `.zip` extension and unzips to a temp directory. It then uses the following routing logic:

| Zip contains | Parsed via | `format_detected` |
|---|---|---|
| `datapackage.json` + CSVs | `model.import_csv_by_class_wide()` | `datapackage` |
| Only `.yaml` / `.yml` files | `model.import_yaml()` per file | `datapackage` |
| Only `.json` files | `model.import_json()` per file | `datapackage` |
| `.h5` / `.hdf5` file | h5py structural check | `hdf5` |
| CSVs (no manifest or mixed) | `model.import_csv_by_class_wide()` | `datapackage` |

**Semantic representation in Fuseki:** All zip-based uploads receive *stub shredding*: only entity-class membership triples (`rdf:type` + `fdb:belongsTo`) are written to the system graph. For entity-level attribute queries, upload YAML or JSON directly (not zipped) to trigger full shredding.

---

## Retrieving a large file without exhausting memory

Multi-GB HDF5 files - grid topology matrices, hourly profiles across thousands of nodes - can
exceed available RAM when loaded with `download_to_dataframe()`, which reads the whole response
before parsing. Stream them to disk instead. (Automatic chunked partitioning is
[planned](../contributing/roadmap.md), not present.)

The standard `download_to_dataframe()` call fetches the full file content into memory before parsing. For files larger than a few hundred MB this risks an out-of-memory crash on a typical analyst laptop.

**Safe pattern: stream to disk first, then read selectively with h5py:**

```python
import cesdh
import h5py

# 1. Stream the file from the gateway directly to a local cache: never loads
#    the full content into RAM.
cesdh.download_to_file("dataset_abc123", destination="./cache_local.h5", repository="project-alpha")

# 2. Open the local file with h5py and read only the arrays you need.
with h5py.File("./cache_local.h5", "r") as f:
    # List top-level keys without reading any data
    print(list(f.keys()))

    # Read a single dataset array: only this slice enters memory
    hourly_profiles = f["networks/profiles"][:]

    # Or read a spatial slice to stay within a memory budget
    first_100_nodes = f["networks/profiles"][:, :100]
```

`download_to_file` streams the response in 8 MB chunks so only one chunk is resident in memory at a time. The file is written to `destination` and the path is returned so you can pass it directly to any downstream tool.

**When to use which method:**

| Method | Best for | Memory footprint |
|---|---|---|
| `cesdh.download_to_dataframe(dataset_id, repository)` | YAML / JSON / small CSV (< ~200 MB) | Full file in RAM |
| `cesdh.download_to_file(dataset_id, destination, repository)` | Large HDF5 / CSV (> 200 MB) | 8 MB per chunk |

> **Tip:** reuse the cached file across sessions

```python
import os

local_path = "./cache_local.h5"
if not os.path.exists(local_path):
    cesdh.download_to_file("dataset_abc123", destination=local_path, repository="project-alpha")

with h5py.File(local_path, "r") as f:
    data = f["networks/profiles"][:]
```

---

---

## Next steps

- [Query into DataFrames](query-into-dataframes.md) - once the data is local.
- [Manage datasets](manage-datasets.md) - versioning and lifecycle for these files.
- [SDK reference: `download_to_file`](../reference/sdk.md#download_to_file) - the exact signature.
- [Troubleshooting](troubleshooting.md) - memory and timeout failures.
