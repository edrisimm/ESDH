# Documentation guidelines

How this documentation set is organised, what belongs where, and how to build and validate it.

---

## Build and serve

The documentation service in `docker-compose.yml` serves the site with live reload:

```bash
docker compose up documentation      # http://localhost:8008
```

Editing any file under `docs/` reloads the browser automatically.

To build standalone:

```bash
python -m pip install mkdocs-material
mkdocs build --strict
```

`--strict` surfaces broken internal links, missing anchors and pages absent from the nav. Treat all
three as errors.

Configuration is `mkdocs.yml` at the repository root. `docs_dir` is `docs/`; `exclude_docs` keeps
`CLAUDE.md` out of the build.

---

## The structure

The site is organised around **user goals**, then Diátaxis within them.

| Section | Answers | Audience |
|---|---|---|
| **Home** | What is this, why does it exist, what can it and can't it do | Anyone, first 60 seconds |
| **Getting Started** | How do I get a working result | A new user, first 30 minutes |
| **Concepts** | What are the moving parts, and why arranged this way | Anyone before non-trivial work |
| **Tutorials** | Teach me by doing, in order | Learners |
| **How-to** | I have a specific task | Practitioners |
| **Reference** | What is the exact signature / predicate / variable | Anyone, on demand |
| **Contributing** | How do I change this | Contributors |

**Rule for Home, Getting Started and Concepts:** no development chronology, no bug post-mortems, no
roadmap items, no "this used to be…". That material lives in
[Design history](design-history.md) and [Migration notes](migration-notes.md), which are linked from
Contributing and nowhere in the main learning path.

---

## Per-layer editorial rules

### `concepts/capabilities/` - what and why, for evaluators

Outcome-focused articles for research managers and new users: what the platform can do and why each
capability matters, without implementation detail.

- Code snippets are governed by the **believability signal**: include one only if removing it makes
  the capability harder to believe or grasp. Two tiers are permitted:
  - *Basic* - a short fragment (a JSON response body, a single call) proving the capability exists.
  - *Advanced* - a specific idiom (a SPARQL pattern, an RDF expression) non-obvious enough that
    prose alone would leave the reader unable to verify the claim.
- No `curl` invocations, no full scripts, no step-by-step command sequences - those belong in
  `how-to/` or `tutorials/`.
- No endpoint paths, request parameters or response field names.
- No version-specific implementation notes; those belong in `reference/`.
- Every article closes with a `> **Go Deeper**` blockquote linking to the technical pages.

### `tutorials/` - learning-oriented, in order

- State prerequisites and the expected result at the top.
- Number files so the intended order is visible in the nav.
- Every command must be runnable from a clearly stated directory.
- Show expected output where it tells the reader whether it worked.
- Build progressively: a tutorial may assume its predecessors, and should say which.

### `how-to/` - task-oriented

- Title is the task: *"Version and branch"*, not *"Versioning"*.
- Assume the stack is running and the SDK is installed; link to Getting Started rather than
  repeating it.
- One page per task. Cross-link rather than duplicating.

### `reference/` - authoritative, terse

- Every signature, default and type comes from the source, not from memory.
- When code and documentation disagree, the code wins and the page is wrong.
- No tutorials, no rationale - link to `concepts/` for the why.

### `contributing/` - maintainers only

Development setup, testing, internals, history, migration. Nothing here is required to use the
platform.

---

## Writing rules

- **Terminology is fixed.** The product is the **Energy Systems Data Hub**, short form **the Data
  Hub**. The Python package is `cesdh`. The repository codename **IDM** appears only in
  maintainer-facing files. Do not introduce further variants.
- **Function naming.** `cesdh.upload_raw()` is the functional API; `client.upload_model()` is the
  client method. They are not interchangeable in prose - name the one the surrounding example uses.
- **Predicates come from [RDF vocabulary](../reference/rdf-vocabulary.md).** Before writing SPARQL
  in any page, check the predicate exists. A wrong predicate returns zero rows silently, which is
  the worst possible failure mode for a copy-paste example.
- **Bind catalog subjects to `?dataset`.** The repository guard injects that exact variable name.
- **Explain a term before using it**, or link to the [glossary](../concepts/glossary.md).
- **End introductory pages with "Next steps".**
- **Never ship a knowingly-broken example**, even as a teaching device.

---

## Editorial policy: CESDM vs Data Hub scope

`cesdm/sweet-cosi-cesdm` - the schema, `CesdmModel`, `ScenarioManager`, delta inflation - is a
trusted, already-validated upstream dependency. This documentation does not re-prove it.

- Use CESDM's own terminology and conventions as the walking example. Do not invent a parallel
  vocabulary.
- Frame proofs around what the **Data Hub** adds on top of CESDM - version-controlled storage,
  automatic delta inflation at ingestion, remote queryability by `dataset_id` alone - not around
  whether CESDM's modelling logic is correct.
- [Tutorial: Scenario deltas](../tutorials/07-scenario-deltas.md) is the canonical example of this
  framing.

---

## Illustrations

The five SVGs under `docs/assets/illustrations/` are **generated, not hand-edited**. Edit the
builder and regenerate:

```bash
python scripts/generate_docs_illustrations.py
```

Stdlib only - no `svgwrite`, no new dependency. The palette and helpers live at the top of the
script; `illustration_0` (the home-page overview) uses absolute positioning, `illustration_1`–`4`
use the strictly-vertical `Builder`. Regenerating is deterministic, so an unrelated change should
produce a zero-byte diff on the other files.

Every illustration needs **descriptive alt text**, not a repeated caption - the diagrams carry
their own titles, and the alt text is the only version a screen-reader user gets.

---

## Validating a change

Before considering a documentation change done:

1. `mkdocs build --strict` - zero broken links, zero missing anchors, zero pages out of nav.
2. Any predicate you wrote exists in `src/gateway/services/rdf_builder.py`.
3. Any signature you wrote matches `src/sdk/__init__.py` or the relevant router.
4. Any path you wrote matches `_build_key()` in `src/ingestion/uploader.py`.
5. Any `curl` you wrote carries `X-CESDH-Repository` if it touches a dataset.

---

## See also

- [Internals](internals.md) - the agent-facing `CLAUDE.md` files and what each covers.
