"""
Provenance Lineage DAG — Energy Systems Data Hub.
Output: docs/assets/provenance_lineage_diagram.png
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import matplotlib.patheffects as pe
import os

# ── Palette ─────────────────────────────────────────────────────────────────
BG           = "#0d1117"
ROOT_BG      = "#0e2244"
ROOT_BD      = "#4a90d9"
SCEN_BG      = "#0e2b1e"
SCEN_BD      = "#2da06a"
SUB_BG       = "#0e1e30"
SUB_BD       = "#3a6ab0"
DEL_BG       = "#2c1800"
DEL_BD       = "#f0a500"
EDGE_DEF     = "#1e3a56"
EDGE_HOT     = "#f0a500"
TEXT_WHITE   = "#ddeeff"
TEXT_DIM     = "#4a7a9a"
TEXT_GREEN   = "#70d8a0"
TEXT_BLUE    = "#80b8e8"
TEXT_GOLD    = "#f0c040"
SHA_COL      = "#3a6888"
SHA_HOT      = "#c08020"
PIN_COL      = "#f0a500"

# ── Canvas ───────────────────────────────────────────────────────────────────
W, H = 24, 14
fig, ax = plt.subplots(figsize=(W, H), dpi=150)
fig.patch.set_facecolor(BG)
ax.set_facecolor(BG)
ax.set_xlim(0, W)
ax.set_ylim(0, H)
ax.axis("off")

# ── Layout constants ─────────────────────────────────────────────────────────
#  Sub-scenario nodes:  NW=2.2, NH=0.80, inner gap=0.40, group gap=0.60
#  8 nodes → 4 groups of 2
NW, NH   = 2.2, 0.80
SNW, SNH = 2.7, 0.84   # scenario
RW,  RH  = 3.6, 0.90   # root

INNER_GAP = 0.40   # gap between two subs inside a group
GROUP_GAP = 0.80   # gap between groups

# Calculate sub-scenario x centers, left-aligned from margin=0.9
margin = 0.90
slot   = NW + INNER_GAP   # 2.60 per within-group step
gslot  = NW + GROUP_GAP   # 3.00 per between-group step (right edge of prev to center of first next)

# Group 0
sx0 = margin + NW / 2               # 1.10 + 0.90 = 2.00  → 2.0
sx1 = sx0 + slot                    # 4.60

# Group 1
sx2 = sx1 + NW / 2 + GROUP_GAP + NW / 2   # 4.60 + 1.10 + 0.80 + 1.10 = 7.60
sx3 = sx2 + slot                           # 10.20

# Group 2
sx4 = sx3 + NW / 2 + GROUP_GAP + NW / 2   # 10.20 + 1.10 + 0.80 + 1.10 = 13.20
sx5 = sx4 + slot                           # 15.80

# Group 3
sx6 = sx5 + NW / 2 + GROUP_GAP + NW / 2   # 15.80 + 1.10 + 0.80 + 1.10 = 18.80
sx7 = sx6 + slot                           # 21.40  → right edge = 21.40+1.10 = 22.50 ✓

SUB_Y  = 3.40
SCEN_Y = 7.00
ROOT_Y = 11.00

# Sub-scenario positions
SUBS = [(sx0, SUB_Y), (sx1, SUB_Y),
        (sx2, SUB_Y), (sx3, SUB_Y),
        (sx4, SUB_Y), (sx5, SUB_Y),
        (sx6, SUB_Y), (sx7, SUB_Y)]

# Scenario centers over their child pairs
SCENARIOS = [
    ((sx0 + sx1) / 2, SCEN_Y),   # 3.30
    ((sx2 + sx3) / 2, SCEN_Y),   # 8.90
    ((sx4 + sx5) / 2, SCEN_Y),   # 14.50
    ((sx6 + sx7) / 2, SCEN_Y),   # 20.10
]

ROOT_X = (SCENARIOS[0][0] + SCENARIOS[3][0]) / 2   # 11.70
ROOT   = (ROOT_X, ROOT_Y)

SCEN_LABELS = ["High Renewables", "Nuclear Extension", "Gas Transition", "Demand Reduction"]
SUB_LABELS  = ["Zürich Region", "Geneva Region",
               "Basel Region",  "Bern Region",
               "Lausanne Region", "St. Gallen Region",
               "Lucerne Region",  "Winterthur Region"]

# Commit SHAs (root→scenario edge, scenario→sub edge)
ROOT_SHAS = ["a3f7b2c", "d8e1f94", "c2b5a61", "f9d3e07"]
SUB_SHAS  = ["b7c4d12", "e3a8f20",
             "91f5c3b", "4d2e8a6",
             "0a7b3f9", "c5d6e12",
             "88a1f4d", "3e9b7c0"]

DELIVERABLE_IDX = 0   # Zürich Region from High Renewables


# ── Helpers ──────────────────────────────────────────────────────────────────
def rounded_box(cx, cy, w, h, bg, border, lw=1.6, r=0.14, alpha=1.0, zorder=3):
    patch = FancyBboxPatch(
        (cx - w / 2, cy - h / 2), w, h,
        boxstyle=f"round,pad=0,rounding_size={r}",
        linewidth=lw, edgecolor=border, facecolor=bg,
        alpha=alpha, zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def txt(cx, cy, s, size=8.0, color=TEXT_WHITE, weight="normal", dy=0, family="monospace"):
    ax.text(cx, cy + dy, s, ha="center", va="center",
            fontsize=size, color=color, fontweight=weight,
            fontfamily=family, zorder=6)


def sha_label(mx, my, sha, hot=False):
    bw, bh = 0.80, 0.22
    rounded_box(mx, my, bw, bh, BG, EDGE_HOT if hot else "#162636",
                lw=0.8, r=0.06, zorder=5)
    ax.text(mx, my, sha, ha="center", va="center",
            fontsize=5.6, color=SHA_HOT if hot else SHA_COL,
            fontfamily="monospace", zorder=6)


def draw_edge(x0, y0, x1, y1, sha, hot=False):
    color = EDGE_HOT if hot else EDGE_DEF
    lw    = 2.2 if hot else 1.2
    arr = FancyArrowPatch(
        (x0, y0), (x1, y1),
        arrowstyle="-|>", mutation_scale=9,
        lw=lw, color=color,
        connectionstyle="arc3,rad=0.0",
        zorder=2,
    )
    if hot:
        arr.set_path_effects([
            pe.withStroke(linewidth=lw + 3.5, foreground=DEL_BD, alpha=0.25)
        ])
    ax.add_patch(arr)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    sha_label(mx, my, sha, hot=hot)


# ── Title bar ────────────────────────────────────────────────────────────────
ax.text(W / 2, H - 0.52,
        "Energy Systems Data Hub — Provenance Lineage",
        ha="center", va="center", fontsize=13.5, color=TEXT_WHITE,
        fontweight="bold", fontfamily="sans-serif", zorder=7)
ax.text(W / 2, H - 0.96,
        "Dataset versioning  ·  Branching  ·  Reproducibility  ·  Auditability",
        ha="center", va="center", fontsize=8, color="#3a6080",
        fontfamily="sans-serif", zorder=7)

# ── Generation row labels (left strip) ───────────────────────────────────────
gen_x = 0.34
for gy, gl in [(ROOT_Y, "GEN 0"), (SCEN_Y, "GEN 1"), (SUB_Y, "GEN 2")]:
    ax.text(gen_x, gy + 0.28, gl, ha="center", va="center",
            fontsize=6.2, color="#1e4060", fontfamily="monospace",
            fontweight="bold", zorder=6)
    sublabels = {ROOT_Y: "Baseline", SCEN_Y: "Scenarios", SUB_Y: "Regional"}
    ax.text(gen_x, gy - 0.10, sublabels[gy], ha="center", va="center",
            fontsize=5.4, color="#16303f", fontfamily="monospace", zorder=6)
    # tick line
    ax.plot([0.56, 0.56], [gy - 0.52, gy + 0.52],
            color="#142030", lw=0.8, zorder=2)

# ── Separator dashes between rows ────────────────────────────────────────────
for sep_y in [9.0, 5.0]:
    ax.plot([0.70, W - 0.3], [sep_y, sep_y],
            color="#16283a", lw=0.7, linestyle="--", dashes=(6, 8), zorder=1)

# ── Root node ────────────────────────────────────────────────────────────────
rx, ry = ROOT
rounded_box(rx, ry, RW, RH, ROOT_BG, ROOT_BD, lw=2.4, r=0.18)
txt(rx, ry, "Swiss Baseline 2020", size=11, weight="bold", color="#90c8ff", dy=0.16)
txt(rx, ry, "energy-repository / main", size=6.6, color="#2d5a88", dy=-0.20, family="monospace")
# HEAD tag on root
rounded_box(rx + RW/2 - 0.52, ry + RH/2 - 0.15, 0.88, 0.22,
            "#0a1828", "#2a5080", lw=0.8, r=0.07)
ax.text(rx + RW/2 - 0.52, ry + RH/2 - 0.15, "HEAD: f1a2b3d",
        ha="center", va="center", fontsize=5.4, color="#3a6898",
        fontfamily="monospace", zorder=7)

# ── Scenario nodes ───────────────────────────────────────────────────────────
for i, (scx, scy) in enumerate(SCENARIOS):
    hot = (i == 0)
    bd  = DEL_BD  if hot else SCEN_BD
    bg  = "#1a2e1a" if hot else SCEN_BG
    lw  = 2.2     if hot else 1.6
    rounded_box(scx, scy, SNW, SNH, bg, bd, lw=lw)
    txt(scx, scy, SCEN_LABELS[i], size=8.8, weight="bold",
        color=TEXT_GOLD if hot else TEXT_GREEN, dy=0.17)
    txt(scx, scy, f"branch / scenario-{i+1}-2030", size=5.8,
        color="#306048" if not hot else "#7a6020", dy=-0.20)
    draw_edge(rx, ry - RH/2, scx, scy + SNH/2, ROOT_SHAS[i], hot=hot)

# ── Sub-scenario nodes ───────────────────────────────────────────────────────
for i, (subx, suby) in enumerate(SUBS):
    par_i  = i // 2
    is_del = (i == DELIVERABLE_IDX)
    hot    = (par_i == 0)

    if is_del:
        # outer glow ring
        rounded_box(subx, suby, NW + 0.18, NH + 0.18, DEL_BG, DEL_BD,
                    lw=0, r=0.18, alpha=0.22, zorder=2)
        rounded_box(subx, suby, NW, NH, DEL_BG, DEL_BD, lw=2.5, r=0.14)
        txt(subx, suby, SUB_LABELS[i], size=8.0, weight="bold",
            color=TEXT_GOLD, dy=0.16)
        txt(subx, suby, f"branch / sub-scenario-{i+1}", size=5.4,
            color="#8a7030", dy=-0.20)
    else:
        bd = SUB_BD
        rounded_box(subx, suby, NW, NH, SUB_BG, bd, lw=1.4)
        txt(subx, suby, SUB_LABELS[i], size=7.8, weight="bold",
            color=TEXT_BLUE, dy=0.16)
        txt(subx, suby, f"branch / sub-scenario-{i+1}", size=5.4,
            color="#284868", dy=-0.20)

    px, py = SCENARIOS[par_i]
    draw_edge(px, py - SNH/2, subx, suby + NH/2, SUB_SHAS[i], hot=is_del)

# ── Client Deliverable pin ───────────────────────────────────────────────────
dx, dy_ = SUBS[DELIVERABLE_IDX]
stem_top    = dy_ - NH / 2 - 0.06
stem_bottom = stem_top - 0.55
badge_y     = stem_bottom - 0.34
sha_y       = badge_y - 0.44

# stem
ax.plot([dx, dx], [stem_top, stem_bottom], color=PIN_COL, lw=1.8, zorder=6)

# badge
bw, bh = 2.80, 0.52
rounded_box(dx, badge_y, bw, bh, "#201000", DEL_BD, lw=1.8, r=0.10, zorder=6)
ax.text(dx - 1.22, badge_y, "★", ha="center", va="center",
        fontsize=9.5, color=PIN_COL, zorder=7)
ax.text(dx + 0.10, badge_y, "CLIENT DELIVERABLE", ha="center", va="center",
        fontsize=7.4, color=PIN_COL, fontweight="bold",
        fontfamily="sans-serif", zorder=7)

# SHA line
ax.text(dx, sha_y, "Pinned commit: #b7c4d12  ·  SHA-256 verified",
        ha="center", va="center", fontsize=5.8, color="#8a6818",
        fontfamily="monospace", zorder=7)

# ── Legend (bottom-right) ────────────────────────────────────────────────────
LX = 15.8    # left edge of legend column
LY = 2.40    # top of legend items
LS = 0.58    # row spacing

legend_items = [
    (ROOT_BD,  ROOT_BG,  "Baseline dataset  (main branch)"),
    (SCEN_BD,  SCEN_BG,  "Scenario variant  (feature branch)"),
    (SUB_BD,   SUB_BG,   "Regional sub-scenario  (child branch)"),
    (DEL_BD,   DEL_BG,   "Pinned client deliverable"),
]
for k, (bd, bg, label_txt) in enumerate(legend_items):
    ly = LY - k * LS
    rounded_box(LX + 0.22, ly, 0.38, 0.25, bg, bd, lw=1.0, r=0.05, zorder=6)
    ax.text(LX + 0.55, ly, label_txt, ha="left", va="center",
            fontsize=6.8, color="#7aaabb", fontfamily="sans-serif", zorder=7)

# SHA / edge legend
sha_y_leg = LY - len(legend_items) * LS - 0.12
ax.plot([LX + 0.04, LX + 0.40], [sha_y_leg, sha_y_leg],
        color=EDGE_DEF, lw=1.2, zorder=6)
ax.text(LX + 0.55, sha_y_leg, "#a3f7b2c  =  commit SHA on every edge",
        ha="left", va="center", fontsize=6.8,
        color="#7aaabb", fontfamily="sans-serif", zorder=7)

hot_y_leg = sha_y_leg - LS
ax.plot([LX + 0.04, LX + 0.40], [hot_y_leg, hot_y_leg],
        color=EDGE_HOT, lw=2.0, zorder=6)
ax.text(LX + 0.55, hot_y_leg, "Audit path to pinned deliverable",
        ha="left", va="center", fontsize=6.8,
        color=TEXT_GOLD, fontfamily="sans-serif", zorder=7)

# legend border
total_h = (len(legend_items) + 2) * LS + 0.30
lbx = LX - 0.18
lby = hot_y_leg - 0.28
lbw = W - lbx - 0.30
lbh = LY - lby + 0.26
rounded_box(lbx + lbw/2, lby + lbh/2, lbw, lbh,
            "#0a1620", "#1a3048", lw=0.8, r=0.16, alpha=0.6, zorder=3)

# ── Watermark ────────────────────────────────────────────────────────────────
ax.text(W - 0.28, 0.22, "Energy Systems Data Hub · CESDH",
        ha="right", va="center", fontsize=5.8,
        color="#162636", fontfamily="sans-serif", zorder=7)

# ── Save ─────────────────────────────────────────────────────────────────────
out_dir  = os.path.join(os.path.dirname(__file__), "..", "docs", "assets")
os.makedirs(out_dir, exist_ok=True)
out_path = os.path.join(out_dir, "provenance_lineage_diagram.png")
plt.tight_layout(pad=0.2)
plt.savefig(out_path, dpi=150, bbox_inches="tight",
            facecolor=BG, edgecolor="none")
print(f"Saved → {os.path.abspath(out_path)}")
