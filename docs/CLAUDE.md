# docs/ - Documentation Engine Context

This directory holds the user-facing documentation for the Energy Systems Data Hub. For
platform-wide context see the root `CLAUDE.md`.

**The editorial rules that used to live here are now published as
[`contributing/documentation.md`](contributing/documentation.md)** - per-layer content rules,
writing conventions, and the validation checklist. Read that file before editing any page; this one
only adds the agent-specific notes.

## Structure

The site is organised around **user goals**, then Diátaxis within them. `mkdocs.yml` at the
repository root is the single source of truth for navigation.

| Directory | Purpose | Audience |
|---|---|---|
| `index.md` | What / why / who / can & cannot / shortest path | Anyone, first 60 seconds |
| `getting-started/` | Requirements, install, first upload, first-run problems | New users, first 30 minutes |
| `concepts/` | Glossary, architecture, repositories, storage, capabilities | Anyone before non-trivial work |
| `tutorials/` | Nine numbered walkthroughs, ascending scope | Learners |
| `how-to/` | Task-oriented procedures | Practitioners |
| `reference/` | API, SDK, RDF vocabulary, configuration, CLI, errors | Anyone, on demand |
| `contributing/` | Dev setup, internals, design history, migration notes | Contributors only |
| `documentation-audit.md` | The audit that produced this structure. **Excluded from the build** via `exclude_docs` - read it in the repository, never link to it from a published page | Maintainers |

## Hard rules for agents editing these files

1. **Home, Getting Started and Concepts carry no development history.** No bug post-mortems, no
   "this used to be…", no roadmap items. That material goes to `contributing/design-history.md` or
   `contributing/migration-notes.md`.

2. **Verify every predicate against `src/gateway/services/rdf_builder.py` before writing SPARQL.**
   `energy:ingestedAt`, `energy:owner`, `energy:version`, `energy:sha256` and `dcterms:title` do
   **not** exist. A wrong predicate returns zero rows silently - the worst failure mode a
   copy-paste example can have. `reference/rdf-vocabulary.md` is the maintained list.

3. **Bind catalog SPARQL subjects to `?dataset`.** `inject_repo_filter()` injects that exact
   variable name; anything else cross-joins every dataset in the project.

4. **Storage paths include the tier:** `{branch}/raw/{dataset_id}/{filename}`.

5. **`dcat:title` is a composed summary, not the filename.** The filename is `energy:fileName`.

6. **One canonical name:** the **Energy Systems Data Hub**, short form **the Data Hub**. The package
   is `cesdh` = **Common Energy Systems Data Hub**, parallel to **CESDM** = Common Energy Systems
   Data *Model*. That `C` is intentional - do not "correct" it to `esdh` anywhere, and do not
   reintroduce "ESDH", "CESDH platform" or "FEN Energy Systems Data Hub" as product names. `IDM` is
   the repository codename and appears only in maintainer-facing files.

7. **Never ship a knowingly-broken example**, even as a teaching device.

8. **Run `mkdocs build --strict` before considering a change done.** Zero warnings is the standard;
   it catches broken links, missing anchors and pages absent from the nav.

## Editorial policy: CESDM vs Data Hub scope

`cesdm/sweet-cosi-cesdm` is a trusted, already-validated upstream dependency, not something this
documentation needs to re-prove. Use CESDM's own terminology as the walking example, and frame
proofs around what the **Data Hub** adds on top of it - versioned storage, automatic delta inflation
at ingestion, remote queryability by `dataset_id` alone. `tutorials/07-scenario-deltas.md` is the
canonical example of this framing.

## Serving

MkDocs Material on <http://localhost:8008> inside the Docker Compose stack, live-reloading from
this directory.

## Token-saving rules

- When updating an article, do not read other folders unless explicitly cross-referencing.
- Output only the precise markdown diff/patch for the modified section; do not rewrite or output
  entire multi-page markdown documents in the terminal.
