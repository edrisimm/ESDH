# First-run problems

The things that most commonly go wrong the first time, and what to do about each. For failures
after the stack is working, see [Troubleshooting](../how-to/troubleshooting.md).

---

## Five things that will trip you up

Each of these has cost someone an afternoon.

### 1. Branch names cannot contain slashes

LakeFS rejects any ref id that is not letters, digits, underscores or dashes, and it cannot start
with a dash. The conventional `experiment/ch-2030` is **rejected**.

```python
branch="experiment-ch-2030"     # ✓
branch="experiment/ch-2030"     # ✗ rejected client-side before any HTTP call
```

The SDK validates this before making a request, so you get a `ValueError` rather than a confusing
server error.

### 2. A rejected upload still returns HTTP 201

Validation failure is a normal, reported outcome - not an exception. The response body carries it:

```python
result = cesdh.upload_raw(...)
if result["status"] == "validation_failed":
    for err in result["validation_hard_errors"]:
        print(err)
```

Check `result["status"]` rather than assuming success because no exception was raised.

### 3. Raw data needs `force_tier="generic"`

Without it the gateway fingerprints your CSV or JSON as a possible CESDM model and may run schema
validation it was never meant to satisfy.

```python
cesdh.upload_raw("measurements.csv", owner="me", repository="proj", force_tier="generic")
```

See [Fix a tier misclassification](../how-to/fix-tier-misclassification.md) for the full decision
table and the reverse case (a real CESDM file misrouted to Tier 1).

### 4. In catalog SPARQL, name your subject `?dataset`

The gateway splices `?dataset energy:inRepository "<your project>"` into every catalog `GRAPH` block
to enforce project isolation. Bind anything else and that injected pattern is unconstrained: you get
each real row back once per dataset **and the rows are not restricted to your project at all**. So
this is not only a duplicate-row nuisance - it is what makes catalog scoping leaky. Always bind
`?dataset`.

```sparql
GRAPH <http://energy.ethz.ch/graph/catalog> {
  ?dataset a dcat:Dataset ; energy:fileName ?filename .    # ✓
}
```

When the subject is a fixed IRI, bind it explicitly:

```sparql
BIND(energy:dataset_abc123 AS ?dataset)
?dataset energy:checksum ?checksum .
```

### 5. Metadata cannot be added after upload

`/search/sparql` refuses `INSERT` and `DELETE` by design, so the catalog is not retro-editable
through the public API. Whatever should be findable must travel with the upload - see
[`dcat_metadata`](../reference/rdf-vocabulary.md#dcat-discovery-metadata).

The one exception is scenario binding, which has a dedicated endpoint:
[`relate_data_to_scenarios()`](../how-to/manage-datasets.md#retrospective-binding).

---

## The stack will not start

### The first build seems stuck

It takes **3–6 minutes**. Fuseki is compiled locally and `ollama-warmup` pulls a ~5 GB model. The
gateway deliberately will not report healthy until warmup finishes. Watch progress:

```bash
make logs SVC=ollama-warmup
```

### `GET /health` never responds

```bash
make ps          # which containers are actually up
make logs        # gateway logs
```

Two log lines confirm the two things that can fail at startup:

```
INFO src.gateway.services.cesdm_store: CESDM schema loaded: 105 classes
INFO src.gateway.services.lakefs_client: Authenticated with LakeFS as admin
```

If the first is missing, the CESDM schema failed to load - check that `cesdm/sweet-cosi-cesdm/`
is present, since it is a separately-cloned dependency and is gitignored by this repository.

If the second is missing, LakeFS did not bootstrap. Confirm `.env` exists and contains
`LAKEFS_ACCESS_KEY_ID` / `LAKEFS_SECRET_ACCESS_KEY`; Compose injects them as
`LAKEFS_INSTALLATION_*` and LakeFS creates the admin from them on first boot.

### LakeFS asks for a setup wizard

You started the stack without `.env`. Stop, create it, and reset LakeFS state:

```bash
docker compose down
cp .env.example .env
rm -rf docker/lakefs/data/*
docker compose up -d
```

---

## `import cesdh` fails

```bash
python -m pip install -e ./src/sdk
```

If you used `pip` or `pip3` instead of `python -m pip`, the package may have landed in a different
interpreter - on macOS `pip3` often resolves to the system Python even inside an activated venv.
Check where it went:

```bash
python -c "import cesdh, sys; print(sys.executable); print(cesdh.__file__)"
```

If `pip install -e` itself fails, upgrade pip first - versions before 21.3 cannot install from a
`pyproject.toml`:

```bash
python -m pip install --upgrade pip
```

---

## `TypeError` on any `cesdh` call

Every function that reaches the gateway requires `repository`. There is no default:

```python
cesdh.list_datasets()                  # TypeError
cesdh.list_datasets("my-project")      # ✓
```

A blank or whitespace-only string raises `ValueError` instead.

---

## HTTP 422 on upload

Two common causes:

- **Missing `X-CESDH-Repository`.** If you are calling the API with `curl`, the header is
  mandatory on every dataset-touching route. The SDK sends it for you.
- **Invalid project name.** It must match `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$` - lowercase
  alphanumeric and hyphens, 1–63 characters. `My_Project` fails; `my-project` works.

A `422` can also mean CESDM hard validation errors; the detail body lists them.

---

## HTTP 409 on upload

An active dataset with the same `(repository, branch, filename)` already exists. The response
includes `detail.existing_dataset_ids` so you can inspect what is there before deciding. Your
options: a different filename, a different branch, or `force=True` to supersede (which keeps the
old version downloadable). See [Tutorial: Versioning](../tutorials/04-versioning.md).

---

## Next steps

- [Troubleshooting](../how-to/troubleshooting.md) - problems after the stack is working.
- [Operate the stack](../how-to/operate-the-stack.md) - reset procedures and `make` targets.
- [Error reference](../reference/errors.md) - every status code and exception.
