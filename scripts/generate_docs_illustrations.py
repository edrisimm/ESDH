"""
Documentation illustrations - CESDM + Data Hub scenario workflows.
Output: docs/assets/illustrations/*.svg

Pure standard-library SVG generation (no svgwrite/drawsvg - neither is an
existing dependency anywhere in this repo, and hand-built markup is enough
for two static card diagrams). Mirrors the layout/palette conventions of
scripts/generate_provenance_diagram.py, adapted to vector output.

Deliberately placed under docs/assets/ rather than cesdm/doc/assets/: cesdm/
is gitignored and pulled independently from its own upstream repo (see root
CLAUDE.md §3), so anything written there would not be tracked by idm's git
history. docs/ is the Data Hub's own, idm-owned documentation tree.

Node/edge labels use the ScenarioManager and cesdh API that actually ships
in cesdm/sweet-cosi-cesdm/tools/scenario_manager.py and src/sdk - verified
against the running code, not the aspirational `generate_scenario_blueprint`/
`reconstruct_full_system`/`update_entity`/`delete_entity` names used in one
still-broken example script (neither exists in the toolbox or in its public
docs; there is no separate `update_entity()` - ScenarioManager exposes
`add_attribute()` on an existing entity ID for updates instead).
"""

import os
from xml.sax.saxutils import escape

# ── Palette (per the CESDM-inspired soft card design system) ────────────────
BG = "#FFFFFF"
INPUT_FILL = "#F8FAFC"
INPUT_STROKE = "#94A3B8"
PROCESS_FILL = "#EFF6FF"
PROCESS_STROKE = "#3B82F6"
OUTPUT_FILL = "#F0FDF4"
OUTPUT_STROKE = "#22C55E"
HUB_FILL = "#1E3A8A"
HUB_STROKE = "#1D4ED8"
TEXT_DARK = "#1E293B"
TEXT_MUTED = "#475569"
TEXT_WHITE = "#FFFFFF"
TEXT_WHITE_MUTED = "#CBD5E1"
ARROW_STROKE = "#94A3B8"
BADGE_FILL = "#FFFFFF"
BADGE_STROKE = "#94A3B8"
BADGE_TEXT = "#0F172A"

FONT = "Inter, system-ui, sans-serif"

WIDTH = 1200
MARGIN_X = 120
CARD_W = WIDTH - 2 * MARGIN_X


def esc(s):
    return escape(str(s))


def text(x, y, s, size=14, weight="normal", color=TEXT_DARK, anchor="middle"):
    return (
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
        f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{esc(s)}</text>'
    )


def card(cx, top, w, h, fill, stroke, stroke_width=1.5):
    x = cx - w / 2
    return (
        f'<rect x="{x}" y="{top}" width="{w}" height="{h}" rx="8" ry="8" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{stroke_width}"/>'
    )


def pill(cx, cy, label):
    w = max(90, 14 + 7.2 * len(label))
    h = 26
    x = cx - w / 2
    y = cy - h / 2
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="13" ry="13" '
        f'fill="{BADGE_FILL}" stroke="{BADGE_STROKE}" stroke-width="1.2"/>'
        f"{text(cx, cy + 4, label, size=12, weight='bold', color=BADGE_TEXT)}"
    )


def arrow(x, y1, y2):
    return (
        f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="{ARROW_STROKE}" '
        f'stroke-width="2" marker-end="url(#arrowhead)"/>'
    )


ARROWHEAD_DEFS = (
    '<defs><marker id="arrowhead" viewBox="0 0 10 10" refX="8" refY="5" '
    'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
    f'<path d="M0,0 L10,5 L0,10 z" fill="{ARROW_STROKE}"/></marker></defs>'
)


class Builder:
    """Accumulates a strictly vertical (no horizontal crowding) card flow."""

    def __init__(self, title, subtitle):
        self.el = []
        self.y = 40
        self.el.append(text(WIDTH / 2, self.y, title, size=20, weight="bold"))
        self.y += 28
        self.el.append(text(WIDTH / 2, self.y, subtitle, size=14, color=TEXT_MUTED))
        self.y += 40
        self._last_cx = WIDTH / 2
        self._last_bottom = None

    def section_label(self, label):
        self.y += 6
        self.el.append(
            text(
                MARGIN_X,
                self.y,
                label.upper(),
                size=13,
                weight="bold",
                color=TEXT_MUTED,
                anchor="start",
            )
        )
        self.y += 22

    def card(
        self,
        title_line,
        subtitle_lines,
        fill,
        stroke,
        title_color=TEXT_DARK,
        subtitle_color=TEXT_MUTED,
        width=CARD_W,
        height=None,
    ):
        n_sub = len(subtitle_lines)
        height = height or (56 + 18 * n_sub)
        cx = WIDTH / 2
        top = self.y
        self.el.append(card(cx, top, width, height, fill, stroke))
        ty = top + 30
        self.el.append(
            text(cx, ty, title_line, size=16, weight="bold", color=title_color)
        )
        for line in subtitle_lines:
            ty += 19
            self.el.append(text(cx, ty, line, size=12, color=subtitle_color))
        self._last_cx = cx
        self._last_bottom = top + height
        self.y = top + height
        return cx, self._last_bottom

    def rows_card(
        self, title_line, rows, fill, stroke, title_color=TEXT_DARK, dark=False
    ):
        """A single card holding N short labelled sub-rows (avoids 3-wide crowding)."""
        row_h = 30
        height = 40 + len(rows) * row_h + 10
        cx = WIDTH / 2
        top = self.y
        self.el.append(card(cx, top, CARD_W, height, fill, stroke))
        self.el.append(
            text(cx, top + 26, title_line, size=16, weight="bold", color=title_color)
        )
        ry = top + 26 + 20
        badge_fill = "#FFFFFF" if dark else PROCESS_STROKE
        badge_opacity = 0.20 if dark else 0.12
        badge_text_color = TEXT_WHITE if dark else PROCESS_STROKE
        detail_color = TEXT_WHITE_MUTED if dark else TEXT_MUTED
        for label, detail in rows:
            row_y = ry + 6
            self.el.append(
                f'<rect x="{cx - CARD_W / 2 + 24}" y="{row_y - 16}" width="86" height="24" '
                f'rx="12" ry="12" fill="{badge_fill}" opacity="{badge_opacity}"/>'
            )
            self.el.append(
                text(
                    cx - CARD_W / 2 + 24 + 43,
                    row_y + 1,
                    label,
                    size=12,
                    weight="bold",
                    color=badge_text_color,
                )
            )
            self.el.append(
                text(
                    cx - CARD_W / 2 + 130,
                    row_y + 1,
                    detail,
                    size=12,
                    color=detail_color,
                    anchor="start",
                )
            )
            ry += row_h
        self._last_cx = cx
        self._last_bottom = top + height
        self.y = top + height
        return cx, self._last_bottom

    def arrow_to_next(self, label=None, gap=64, highlight=False):
        x = self._last_cx
        y1 = self._last_bottom
        y2 = y1 + gap
        stroke = HUB_STROKE if highlight else ARROW_STROKE
        width = 3.5 if highlight else 2
        self.el.append(
            f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="{stroke}" '
            f'stroke-width="{width}" marker-end="url(#arrowhead)"/>'
        )
        if label:
            self.el.append(pill(x, (y1 + y2) / 2, label))
        self.y = y2

    def footnote(self, line):
        self.y += 24
        self.el.append(text(WIDTH / 2, self.y, line, size=11.5, color=TEXT_MUTED))
        self.y += 20

    def render(self):
        height = max(800, int(self.y + 30))
        body = "".join(self.el)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" '
            f'width="{WIDTH}" height="{height}">'
            f'<rect x="0" y="0" width="{WIDTH}" height="{height}" fill="{BG}"/>'
            f"{ARROWHEAD_DEFS}{body}</svg>"
        )


# ── Landscape triptych primitives (illustration 0 only) ─────────────────────
# The Builder above is strictly vertical, which suits a step-by-step pipeline
# but cannot express "CESDM sits upstream" or "one upload splits two ways".
# The home-page overview needs a left-to-right IN -> HUB -> OUT reading, so it
# gets its own small set of absolute-position helpers rather than bending
# Builder into a shape it was not designed for.

OVR_MARGIN = 50
COL_IN_X, COL_IN_W = 50, 270
COL_HUB_X, COL_HUB_W = 430, 340
COL_OUT_X, COL_OUT_W = 880, 270

CESDM_FILL = "#FFFBEB"
CESDM_STROKE = "#D97706"
CESDM_TEXT = "#92400E"


def ltext(x, y, s, size=12, weight="normal", color=TEXT_DARK):
    return text(x, y, s, size=size, weight=weight, color=color, anchor="start")


def dashed_card(x, top, w, h, fill, stroke):
    return (
        f'<rect x="{x}" y="{top}" width="{w}" height="{h}" rx="8" ry="8" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="1.5" '
        f'stroke-dasharray="7 5"/>'
    )


def plain_card(x, top, w, h, fill, stroke, sw=1.5):
    return (
        f'<rect x="{x}" y="{top}" width="{w}" height="{h}" rx="8" ry="8" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
    )


def h_arrow(x1, x2, y, label=None, strong=False):
    stroke = HUB_STROKE if strong else ARROW_STROKE
    width = 3.5 if strong else 2.2
    marker = "arrowhead-strong" if strong else "arrowhead"
    out = (
        f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{stroke}" '
        f'stroke-width="{width}" marker-end="url(#{marker})"/>'
    )
    if label:
        out += pill((x1 + x2) / 2, y - 24, label)
    return out


def v_arrow(x, y1, y2, label=None, strong=False):
    stroke = HUB_STROKE if strong else ARROW_STROKE
    width = 3.5 if strong else 2.2
    marker = "arrowhead-strong" if strong else "arrowhead"
    out = (
        f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="{stroke}" '
        f'stroke-width="{width}" marker-end="url(#{marker})"/>'
    )
    if label:
        out += pill(x, (y1 + y2) / 2, label)
    return out


STRONG_ARROWHEAD_DEFS = (
    '<marker id="arrowhead-strong" viewBox="0 0 10 10" refX="8" refY="5" '
    'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
    f'<path d="M0,0 L10,5 L0,10 z" fill="{HUB_STROKE}"/></marker>'
)


def build_illustration_0():
    """Home-page overview: what goes in, what the Hub does, what comes out,
    and where CESDM sits relative to all of it."""
    el = []
    W = WIDTH

    # ── Title ───────────────────────────────────────────────────────────────
    el.append(
        text(
            W / 2, 44, "The Energy Systems Data Hub at a glance", size=22, weight="bold"
        )
    )
    el.append(
        text(
            W / 2,
            70,
            "One upload keeps the bytes and makes the contents queryable \u2014 permanently, by dataset_id",
            size=13.5,
            color=TEXT_MUTED,
        )
    )

    # ── CESDM band (upstream, dashed = not part of the Hub) ────────────────
    cy_top = 100
    cband_x, cband_w = 300, 600
    el.append(dashed_card(cband_x, cy_top, cband_w, 74, CESDM_FILL, CESDM_STROKE))
    el.append(
        text(
            W / 2,
            cy_top + 28,
            "CESDM \u00b7 Common Energy Systems Data Model",
            size=15,
            weight="bold",
            color=CESDM_TEXT,
        )
    )
    el.append(
        text(
            W / 2,
            cy_top + 50,
            "maintained upstream \u00b7 read-only to the Hub \u00b7 the authority on what \u201cvalid\u201d means",
            size=11.5,
            color=CESDM_TEXT,
        )
    )

    top = 250
    height = 286
    bottom = top + height
    mid = top + height / 2

    # CESDM -> Hub, the validation relationship
    el.append(v_arrow(W / 2, cy_top + 74, top, "validates every upload"))

    # ── Column 1: what you put in ──────────────────────────────────────────
    el.append(plain_card(COL_IN_X, top, COL_IN_W, height, INPUT_FILL, INPUT_STROKE))
    el.append(
        text(
            COL_IN_X + COL_IN_W / 2, top + 30, "What you put in", size=15, weight="bold"
        )
    )
    tiers = [
        (
            "Raw assets",
            "Tier 1",
            "CSV \u00b7 JSON \u00b7 YAML \u00b7 HDF5 \u00b7 ZIP",
            "profiles, time series, configs",
        ),
        (
            "CESDM data",
            "Tier 2",
            "JSON \u00b7 YAML \u00b7 CSV",
            "a validated energy system model",
        ),
        (
            "Scenario blueprints",
            "Tier 3",
            "YAML only",
            "baselines and change-only deltas",
        ),
    ]
    ty = top + 60
    for name, tier, formats, detail in tiers:
        el.append(ltext(COL_IN_X + 20, ty + 12, name, size=12.5, weight="bold"))
        bw = 46
        el.append(
            f'<rect x="{COL_IN_X + COL_IN_W - 20 - bw}" y="{ty}" width="{bw}" height="19" '
            f'rx="9.5" ry="9.5" fill="{INPUT_STROKE}" opacity="0.22"/>'
        )
        el.append(
            text(
                COL_IN_X + COL_IN_W - 20 - bw / 2,
                ty + 13,
                tier,
                size=10.5,
                weight="bold",
                color=TEXT_MUTED,
            )
        )
        el.append(ltext(COL_IN_X + 20, ty + 30, formats, size=10.5, color=TEXT_MUTED))
        el.append(ltext(COL_IN_X + 20, ty + 46, detail, size=11, color=TEXT_MUTED))
        ty += 70
    el.append(
        text(
            COL_IN_X + COL_IN_W / 2,
            bottom - 16,
            "the tier is detected from the file itself",
            size=10.5,
            color=TEXT_MUTED,
        )
    )

    # ── Column 2: the Hub ──────────────────────────────────────────────────
    el.append(plain_card(COL_HUB_X, top, COL_HUB_W, height, HUB_FILL, HUB_STROKE, sw=2))
    el.append(
        text(
            COL_HUB_X + COL_HUB_W / 2,
            top + 32,
            "The Data Hub",
            size=17,
            weight="bold",
            color=TEXT_WHITE,
        )
    )
    el.append(
        text(
            COL_HUB_X + COL_HUB_W / 2,
            top + 53,
            "one API \u00b7 one call \u00b7 no storage credentials",
            size=11,
            color=TEXT_WHITE_MUTED,
        )
    )

    sub_w, sub_h, sub_top = 148, 132, top + 70
    sub_l_x = COL_HUB_X + 16
    sub_r_x = COL_HUB_X + COL_HUB_W - 16 - sub_w
    for sx, lines in [
        (
            sub_l_x,
            [
                "LakeFS over MinIO",
                "Keeps the bytes",
                "versioned commits",
                "SHA-256 checksums",
                "nothing overwritten",
            ],
        ),
        (
            sub_r_x,
            [
                "Apache Jena Fuseki",
                "Keeps the meaning",
                "DCAT \u00b7 PROV-O \u00b7 CESDM",
                "shredded to triples",
                "queried with SPARQL",
            ],
        ),
    ]:
        el.append(
            f'<rect x="{sx}" y="{sub_top}" width="{sub_w}" height="{sub_h}" rx="7" ry="7" '
            f'fill="#FFFFFF" opacity="0.10"/>'
        )
        el.append(
            f'<rect x="{sx}" y="{sub_top}" width="{sub_w}" height="{sub_h}" rx="7" ry="7" '
            f'fill="none" stroke="#FFFFFF" stroke-opacity="0.35" stroke-width="1"/>'
        )
        cx = sx + sub_w / 2
        el.append(
            text(cx, sub_top + 24, lines[0], size=11.5, weight="bold", color=TEXT_WHITE)
        )
        el.append(
            text(cx, sub_top + 45, lines[1], size=11.5, weight="bold", color="#93C5FD")
        )
        yy = sub_top + 68
        for ln in lines[2:]:
            el.append(text(cx, yy, ln, size=10.5, color=TEXT_WHITE_MUTED))
            yy += 17

    el.append(
        text(
            COL_HUB_X + COL_HUB_W / 2,
            bottom - 22,
            "both written in one transaction \u2014 or neither is",
            size=11,
            weight="bold",
            color="#93C5FD",
        )
    )

    # ── Column 3: what you get back ────────────────────────────────────────
    el.append(plain_card(COL_OUT_X, top, COL_OUT_W, height, OUTPUT_FILL, OUTPUT_STROKE))
    el.append(
        text(
            COL_OUT_X + COL_OUT_W / 2,
            top + 30,
            "What you get back",
            size=15,
            weight="bold",
        )
    )
    outs = [
        ("dataset_id", "a permanent handle to those bytes"),
        ("DataFrame", "download_to_dataframe()"),
        ("Search", "SPARQL, or plain English"),
        ("Lineage", "who made it, from what, when"),
        ("The file", "byte-identical, checksum-verified"),
    ]
    oy = top + 56
    for label, detail in outs:
        el.append(
            f'<circle cx="{COL_OUT_X + 26}" cy="{oy + 8}" r="3.5" fill="{OUTPUT_STROKE}"/>'
        )
        el.append(ltext(COL_OUT_X + 40, oy + 12, label, size=12.5, weight="bold"))
        el.append(ltext(COL_OUT_X + 40, oy + 28, detail, size=10.5, color=TEXT_MUTED))
        oy += 41
    el.append(
        text(
            COL_OUT_X + COL_OUT_W / 2,
            bottom - 16,
            "from any machine, months later",
            size=10.5,
            color=TEXT_MUTED,
        )
    )

    # ── Horizontal flow arrows ─────────────────────────────────────────────
    el.append(
        h_arrow(COL_IN_X + COL_IN_W + 6, COL_HUB_X - 6, mid, "upload once", strong=True)
    )
    el.append(
        h_arrow(
            COL_HUB_X + COL_HUB_W + 6, COL_OUT_X - 6, mid, "ask anything", strong=True
        )
    )

    # ── Closing line: the CESDM relationship, stated plainly ───────────────
    fy = bottom + 46
    el.append(
        text(
            W / 2,
            fy,
            "CESDM defines what a valid energy model is. The Data Hub makes every version of one permanent, findable and reproducible.",
            size=12.5,
            weight="bold",
            color=TEXT_DARK,
        )
    )
    el.append(
        text(
            W / 2,
            fy + 22,
            "Nothing you already do in CESDM changes \u2014 the Hub is the layer underneath that remembers it.",
            size=11.5,
            color=TEXT_MUTED,
        )
    )

    total_h = int(fy + 48)
    body = "".join(el)
    defs = (
        '<defs><marker id="arrowhead" viewBox="0 0 10 10" refX="8" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{ARROW_STROKE}"/></marker>'
        f"{STRONG_ARROWHEAD_DEFS}</defs>"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {total_h}" '
        f'width="{W}" height="{total_h}">'
        f'<rect x="0" y="0" width="{W}" height="{total_h}" fill="{BG}"/>'
        f"{defs}{body}</svg>"
    )


def build_illustration_1():
    b = Builder(
        "CH & Neighbours - CESDM ⇄ CESDH Exchange",
        "What crosses the exchange layer, in each direction",
    )

    b.section_label("CESDM Model Build - examples/tutorial_ch_neighbours.py")
    b.card(
        "Schema + Library",
        ["build_model_from_yaml() + m.import_library()"],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next()
    b.card(
        "Regions & Buses",
        ["5 GeographicalRegions · 5 ElectricalBus + BusLocationView"],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next()
    b.card(
        "Generation & Hydro",
        ["11 generation units · full hydro portfolio (RoR/Reservoir/PHS)"],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next()
    b.card(
        "Interconnectors",
        ["8 cross-border NTC links, CH ↔ DE/FR/IT/AT"],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next()
    b.card(
        "Validated Model",
        ["CesdmModel m - m.validate() passes"],
        INPUT_FILL,
        INPUT_STROKE,
    )

    b.arrow_to_next("IN → 7 export formats", gap=80, highlight=True)

    b.section_label(
        "CESDH Gateway - the exchange layer - project_tutorial_ch_neighbours.py"
    )
    b.rows_card(
        "CESDH Data Hub Gateway ⇄",
        [
            ("Branch", "client.create_branch(run-<timestamp>) - isolates this run"),
            ("Validate", "CESDM schema gate - routes YAML/JSON to full shred"),
            ("Store", "LakeFS commit (versioned) + MinIO object (raw bytes)"),
            ("Catalog", "Fuseki DCAT + PROV-O, then client.create_tag(...)"),
        ],
        HUB_FILL,
        HUB_STROKE,
        title_color=TEXT_WHITE,
        dark=True,
    )

    b.arrow_to_next("OUT → dataset_id · lakefs_uri · tag", gap=80, highlight=True)

    b.section_label("Verification & Reuse - what comes back out")
    b.rows_card(
        "Round-trip Consumers",
        [
            ("Search", "client.search('Switzerland hydro reservoir') → metadata"),
            ("List", "client.list_datasets(branch=run_branch) → deterministic proof"),
            (
                "Reuse",
                "download_to_file() → feeds PyPSA · Calliope · OSeMOSYS · custom solvers",
            ),
        ],
        OUTPUT_FILL,
        OUTPUT_STROKE,
        title_color="#14532D",
    )

    b.footnote(
        "Every node and payload label is checked against "
        "examples/tutorial_ch_neighbours.py and examples_cesdh/project_tutorial_ch_neighbours.py."
    )
    return b.render()


def build_illustration_2():
    b = Builder(
        "5-Minute Quickstart - Scenario Derivation Pipeline",
        "docs/tutorials/five_minute_proof.md, illustrated",
    )

    b.card(
        "Step 1 · Reference Setup",
        ["REF_YAML · scenario_id · target_year=2035 · schema_path"],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next("from_yaml()")

    b.card(
        "Step 2 · ScenarioManager",
        ["ScenarioManager.from_yaml(reference_yaml_path=REF_YAML, ...)"],
        PROCESS_FILL,
        PROCESS_STROKE,
        title_color="#1E40AF",
    )
    b.arrow_to_next()

    b.rows_card(
        "Step 3 · Entity Playground",
        [
            ("Add", "add_entity() + add_attribute()"),
            ("Update", "add_attribute() on an existing ID"),
            ("Delete", "del_entity() - available, not required"),
        ],
        PROCESS_FILL,
        PROCESS_STROKE,
        title_color="#1E40AF",
    )
    b.arrow_to_next("sync_from_model()")

    b.card(
        "Step 4 · Reconstruct & Verify",
        [
            "export_blueprint_yaml() → cesdh.upload_raw() × 2 (baseline + delta)",
            "Data Hub inflates the delta automatically at ingestion time",
            "get_system_nodes() → 3,270 entities - matches the toolbox exactly",
        ],
        HUB_FILL,
        HUB_STROKE,
        title_color=TEXT_WHITE,
        subtitle_color=TEXT_WHITE_MUTED,
        height=118,
    )

    b.footnote(
        "There is no generate_scenario_blueprint()/reconstruct_full_system()/"
        "update_entity() in this toolbox - labels above are the real API."
    )
    return b.render()


def build_illustration_3():
    """Raw open-data lifecycle: stage -> index -> search -> fetch/link to CESDM.

    Mirrors examples_cesdh/raw_data_hub_lifecycle.py step for step, so the
    diagram and the runnable example never drift apart.
    """
    b = Builder(
        "Raw Data Lifecycle on the Energy Systems Data Hub",
        "Open time series staged, DCAT-indexed, searched and fetched - "
        "no CESDM model required",
    )

    b.section_label("1 · raw open datasets")
    b.rows_card(
        "Staging - ./data/raw_staging/",
        [
            ("ZENODO", "CH_solar_irradiation_2024.csv - hourly GHI, W/m²"),
            ("OPSD", "DE_wind_onshore_generation_2024.csv - hourly actuals, MW"),
            ("DATAVERSE", "CH_household_demand_profiles.csv - residential load, kW"),
        ],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next("upload_raw(force_tier='generic')", highlight=True)

    b.section_label("2 · esdh repository & dcat indexing")
    b.rows_card(
        "LakeFS branch  +  Fuseki catalog graph",
        [
            ("STORE", "MinIO object · LakeFS commit on dev/2024-update"),
            ("INDEX", "dcat:title · dcat:format · dcat:mediaType · energy:fileName"),
            ("TAG", "dcat:keyword ← spatial coverage, format (switzerland, csv)"),
            ("DESCRIBE", "dcat:description ← carrier · units · resolution · licence"),
        ],
        HUB_FILL,
        HUB_STROKE,
        title_color=TEXT_WHITE,
        dark=True,
    )
    b.arrow_to_next("SPARQL over the catalog graph")

    b.section_label("3 · metadata search & filtering")
    b.rows_card(
        "Query by DCAT attribute - not by filename",
        [
            ("FILTER", 'dcat:keyword CONTAINS "switzerland"'),
            ("FILTER", 'dcat:description CONTAINS "carrier: solar"'),
            ("SCOPE", "energy:inRepository injected per request - tenant isolated"),
            ("RESULT", "1 hit · CH_solar_irradiation_2024.csv"),
        ],
        PROCESS_FILL,
        PROCESS_STROKE,
    )
    b.arrow_to_next("download_to_file(dataset_id)", highlight=True)

    b.section_label("4 · programmatic fetch & downstream link")
    b.rows_card(
        "./data/downloaded_from_esdh/  →  CESDM",
        [
            ("VERIFY", "SHA-256 round-trip - byte-identical to the staged file"),
            ("REUSE", "hand the profile to a CESDM Profile entity"),
            ("TRACE", "derived_from + run_id record what produced what"),
        ],
        OUTPUT_FILL,
        OUTPUT_STROKE,
    )

    b.footnote(
        "Every arrow is one cesdh SDK call - no LakeFS, MinIO or Fuseki "
        "credentials ever reach the researcher's script."
    )
    return b.render()


def build_illustration_4():
    """Two-researcher handoff: curated baseline -> branch -> experiment -> lineage.

    Mirrors examples_cesdh/multi_researcher_cesdm_workflow.py step for step so
    the diagram and the runnable script cannot drift apart.
    """
    b = Builder(
        "Multi-Researcher Lineage on ESDH",
        "Researcher A curates the baseline; Researcher B branches, models "
        "and publishes a fully back-traceable result",
    )

    b.section_label("1 \u00b7 researcher a \u2014 main branch")
    b.rows_card(
        "Curated raw baseline  \u00b7  tag v1-0-0-raw-data",
        [
            ("PVGIS", "CH_solar_irradiation_2024.csv \u2014 hourly GHI, W/m\u00b2"),
            ("OPSD", "DE_wind_onshore_generation_2024.csv \u2014 hourly actuals, MW"),
            (
                "DATAVERSE",
                "CH_household_demand_profiles.csv \u2014 residential load, kW",
            ),
            (
                "DCAT",
                "carrier \u00b7 unit \u00b7 resolution \u00b7 licence \u00b7 spatial coverage",
            ),
        ],
        INPUT_FILL,
        INPUT_STROKE,
    )
    b.arrow_to_next("create_branch(source='main')", highlight=True)

    b.section_label("2 \u00b7 branching event")
    b.card(
        "experiment-ch-res-expansion-2030",
        [
            "Forked from the tagged baseline commit \u2014 main stays untouched",
            "LakeFS ref ids allow letters, digits, _ and - only: no 'experiment/\u2026'",
        ],
        PROCESS_FILL,
        PROCESS_STROKE,
    )
    b.arrow_to_next("download_to_file(dataset_id) + sha256 verify")

    b.section_label("3 \u00b7 researcher b \u2014 experiment branch")
    b.rows_card(
        "Model, edit, solve",
        [
            ("LINK", "3 raw profiles bound as CESDM Profile entities (esdh:// URI)"),
            ("ADD", "SolarGenerationUnit pv.ch.expansion_2030  +5 000 MW"),
            (
                "MODIFY",
                "interconnector uprated via add_attribute() \u2014 no update_entity()",
            ),
            ("DELTA", "declare_scenario \u2192 blueprint: 2 KB vs 68 KB full model"),
            ("SOLVE", "downstream run \u2192 cost \u00b7 CO\u2082 \u00b7 curtailment"),
        ],
        HUB_FILL,
        HUB_STROKE,
        title_color=TEXT_WHITE,
        dark=True,
    )
    b.arrow_to_next("commit blueprint + manifest ONLY", highlight=True)

    b.section_label("4 \u00b7 lineage manifest")
    b.rows_card(
        "lineage_manifest.json  \u2014  the back-trace record",
        [
            ("PINS", "each input by dataset_id AND sha256"),
            ("POINTS", "base_dataset_commit \u2192 v1-0-0-raw-data"),
            ("RECORDS", "blueprint hash \u00b7 solver version \u00b7 output summary"),
            ("PROV-O", "derived_from + run_id written by the gateway"),
        ],
        OUTPUT_FILL,
        OUTPUT_STROKE,
    )

    b.footnote(
        "Not uploaded: the full modified model, copies of the inputs, or solver "
        "intermediates \u2014 all reconstructable, and duplicates can silently diverge."
    )
    return b.render()


def main():
    out_dir = os.path.join(
        os.path.dirname(__file__), "..", "docs", "assets", "illustrations"
    )
    os.makedirs(out_dir, exist_ok=True)

    targets = [
        ("illustration_0_platform_overview.svg", build_illustration_0),
        ("illustration_1_ch_neighbours_data_flow.svg", build_illustration_1),
        ("illustration_2_quickstart_5min_pipeline.svg", build_illustration_2),
        ("illustration_3_esdh_raw_data_lifecycle.svg", build_illustration_3),
        ("illustration_4_multi_researcher_lineage.svg", build_illustration_4),
    ]
    for filename, builder in targets:
        svg = builder()
        out_path = os.path.join(out_dir, filename)
        with open(out_path, "w") as f:
            f.write(svg)
        print(f"Saved -> {os.path.abspath(out_path)}")


if __name__ == "__main__":
    main()
