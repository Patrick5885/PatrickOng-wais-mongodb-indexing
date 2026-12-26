"""Builds the report figures (300 dpi PNG) from results/*.csv.
Usage: python make_figures.py
"""
import csv
import os
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

HERE = os.path.dirname(os.path.abspath(__file__))
RES, FIG = os.path.join(HERE, "results"), os.path.join(HERE, "figures")
os.makedirs(FIG, exist_ok=True)

STRAT = ["S0_NoIndex", "S1_SingleField", "S2_NaiveCompound", "S3_WAIS"]
LABEL = {"S0_NoIndex": "S0 No index", "S1_SingleField": "S1 Single-field",
         "S2_NaiveCompound": "S2 Naive compound", "S3_WAIS": "S3 WAIS (proposed)"}
COLOR = {"S0_NoIndex": "#257de0", "S1_SingleField": "#f47230",
         "S2_NaiveCompound": "#f2a600", "S3_WAIS": "#00b894"}
TXT, TXT2 = "#191919", "#666666"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": TXT2,
                     "axes.labelcolor": TXT, "xtick.color": TXT2, "ytick.color": TXT2,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.6,
                     "axes.axisbelow": True, "legend.frameon": False})


def read(name):
    with open(os.path.join(RES, name)) as f:
        return list(csv.DictReader(f))


Q = read("query_results.csv"); E = read("explain_results.csv"); S = read("strategy_results.csv")
SIZES = sorted({int(r["size"]) for r in S}); NMAX = max(SIZES)
QUERIES = sorted({r["query"] for r in Q})


def save(fig, name):
    fig.savefig(os.path.join(FIG, name), dpi=300, bbox_inches="tight")
    plt.close(fig)


def grouped(ax, groups, series_vals, ylabel, log=True):
    w = 0.8 / len(STRAT)
    for i, s in enumerate(STRAT):
        xs = [g + (i - 1.5) * w for g in range(len(groups))]
        ax.bar(xs, series_vals[s], width=w * 0.9, color=COLOR[s], label=LABEL[s], edgecolor="white", linewidth=0.6)
    ax.set_xticks(range(len(groups))); ax.set_xticklabels(groups)
    ax.set_ylabel(ylabel)
    if log:
        ax.set_yscale("log")


# Fig 2: per-query p95 latency at the largest size
fig, ax = plt.subplots(figsize=(3.5, 2.6))
vals = {s: [float(next(r["p95_ms"] for r in Q if int(r["size"]) == NMAX and r["strategy"] == s and r["query"] == q))
            for q in QUERIES] for s in STRAT}
grouped(ax, QUERIES, vals, "p95 latency (ms, log scale)")
ax.legend(ncol=2, fontsize=6.5, loc="upper center", bbox_to_anchor=(0.5, -0.12))
save(fig, "fig2_p95_per_query.png")

# Fig 3: scalability of weighted mean latency
fig, ax = plt.subplots(figsize=(3.5, 2.6))
for s in STRAT:
    ys = [float(next(r["weighted_mean_ms"] for r in S if int(r["size"]) == n and r["strategy"] == s)) for n in SIZES]
    ax.plot([n / 1000 for n in SIZES], ys, marker="o", markersize=4, linewidth=2, color=COLOR[s], label=LABEL[s])
ax.set_yscale("log"); ax.set_xlabel("Collection size (thousand documents)")
ax.set_ylabel("Workload-weighted mean latency (ms)")
ax.legend(fontsize=7, loc="upper center", bbox_to_anchor=(0.45, -0.22), ncol=2)
save(fig, "fig3_scalability.png")

# Fig 4: documents examined per document returned (selectivity efficiency) at largest size
fig, ax = plt.subplots(figsize=(3.5, 2.6))
vals = {}
for s in STRAT:
    v = []
    for q in QUERIES:
        r = next(r for r in E if int(r["size"]) == NMAX and r["strategy"] == s and r["query"] == q)
        examined = max(int(r["docsExamined"]), int(r["keysExamined"]))
        v.append(max(examined, 1) / max(int(r["nReturned"]), 1))
    vals[s] = v
grouped(ax, QUERIES, vals, "Entries examined / returned (log)")
ax.axhline(1, color=TXT2, linewidth=0.8, linestyle="--")
ax.text(-0.45, 1.25, "ideal = 1", color=TXT2, fontsize=7, ha="left")
ax.legend(ncol=2, fontsize=6.5, loc="upper center", bbox_to_anchor=(0.5, -0.12))
save(fig, "fig4_examined_ratio.png")

# Fig 5: storage & write cost (two separate panels, no dual axis)
fig, (a1, a2) = plt.subplots(1, 2, figsize=(3.5, 2.3))
rows = {s: next(r for r in S if int(r["size"]) == NMAX and r["strategy"] == s) for s in STRAT}
names = [LABEL[s].replace(" (proposed)", "") for s in STRAT]
# Calculate additional index storage against the no-index baseline.
baseline_mb = float(rows["S0_NoIndex"]["total_index_mb"])
additional_index_mb = {
    s: float(rows[s]["total_index_mb"]) - baseline_mb
    for s in STRAT
}

a1.bar(
    names,
    [additional_index_mb[s] for s in STRAT],
    color=[COLOR[s] for s in STRAT]
)
a1.set_ylabel("Additional index size (MB)", fontsize=7); a1.set_title("(a) Storage", fontsize=7.5, color=TXT, loc="left")
W = {r["strategy"]: r for r in read("write_results.csv")}
a2.bar(names, [float(W[s]["insert_mean"]) / 1000 for s in STRAT], color=[COLOR[s] for s in STRAT],
       yerr=[float(W[s]["insert_sd"]) / 1000 for s in STRAT], error_kw={"elinewidth": 0.8, "ecolor": TXT2, "capsize": 2})
a2.set_ylabel("Inserts (k docs/s)", fontsize=7); a2.set_title("(b) Write throughput (365K docs)", fontsize=7.5, color=TXT, loc="left")
sd = [0] * 4 + [float(W[s]["insert_sd"]) / 1000 for s in STRAT]
for a, off in ((a1, [0] * 4), (a2, sd[4:])):
    a.tick_params(axis="x", labelsize=6.5)
    a.set_xticks(range(4)); a.set_xticklabels(["S0", "S1", "S2", "S3\nWAIS"])
    for p, o in zip(a.patches, off):
        a.annotate(f"{p.get_height():.1f}", (p.get_x() + p.get_width() / 2, p.get_height() + o),
                   xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=6, color=TXT)
    a.margins(y=0.15)
fig.tight_layout(w_pad=1.2)
save(fig, "fig5_storage_write.png")

# Fig 1: methodology flowchart
fig, ax = plt.subplots(figsize=(3.5, 5.2)); ax.axis("off"); ax.set_xlim(0, 10); ax.set_ylim(0, 24.5)
steps = ["1. Problem & objectives (O1-O4)", "2. Literature review: 20 papers\n(index advisors, learned & LSM indexes,\nNoSQL benchmarks)",
         "3. Workload analysis: 6 query templates\n+ frequencies (e-commerce orders)", "4. Design WAIS: ESR order, covering,\npartial indexes, redundancy pruning",
         "5. Generate synthetic data\n(100K / 500K / 1M documents, seed 42)", "6. For each strategy S0-S3:\nbuild indexes -> 30 timed runs/query\n-> explain() -> write test",
         "7. Integrity & RBAC experiments\n($jsonSchema, unique, roles)", "8. Analyse: p50/p95, examined ratio,\nindex MB, write ops/s, scalability",
         "9. Validate vs explain plans, MongoDB\ndocs & literature -> conclude"]
y = 24.2
for i, t in enumerate(steps):
    h = 1.2 + 0.55 * t.count("\n")
    box = FancyBboxPatch((0.6, y - h), 8.8, h, boxstyle="round,pad=0.05,rounding_size=0.3",
                         facecolor="#e9f5f1" if i in (3, 5) else "#eef4fc", edgecolor="#2370cd", linewidth=0.8)
    ax.add_patch(box); ax.text(5, y - h / 2, t, ha="center", va="center", fontsize=6.6, color=TXT)
    if i < len(steps) - 1:
        ax.annotate("", xy=(5, y - h - 0.55), xytext=(5, y - h), arrowprops=dict(arrowstyle="-|>", color=TXT2, lw=0.8))
    y -= h + 0.55
save(fig, "fig1_methodology.png")

# Fig 6: system architecture (column width)
fig, ax = plt.subplots(figsize=(3.5, 4.3)); ax.axis("off"); ax.set_xlim(0, 20); ax.set_ylim(0, 25)
def box(x, y, w, h, t, fc="#eef4fc", fs=6.0, bold=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.05,rounding_size=0.3", facecolor=fc,
                                edgecolor="#2370cd", linewidth=0.8))
    ax.text(x + w / 2, y + h / 2, t, ha="center", va="center", fontsize=fs, color=TXT, weight="bold" if bold else "normal")
def arrow(x1, y1, x2, y2):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="-|>", color=TXT2, lw=0.8))
box(0.3, 21.0, 9.2, 3.6, "Python client (PyMongo)\ndata generator,\nworkload Q1-Q6, timers")
box(10.5, 21.0, 9.2, 3.6, "Principals (RBAC)\napp_service, analyst,\ndba_index")
box(0.3, 4.6, 19.4, 15.0, "", fc="#f7f7f7")
ax.text(10, 18.8, "MongoDB 8.0 server (WiredTiger)", ha="center", fontsize=6.6, color=TXT, weight="bold")
box(1.0, 13.6, 8.6, 4.4, "Query planner\n+ plan cache\nexplain()\nexecutionStats")
box(10.4, 13.6, 8.6, 4.4, "orders collection\n$jsonSchema validator\nunique order_no")
box(1.0, 5.3, 18.0, 7.4, "WAIS index set (B-tree)\nI1 customer_id, order_date, amount (covering)\nI2 status, region, order_date, amount\n    partial: status in {pending, processing}\nI3 category, order_date, region, amount (covering)\nI4 amount, partial: amount >= 1000", fc="#e9f5f1")
box(1.5, 0.2, 17.0, 3.4, "results (CSV / JSON)\nmake_figures.py -> report tables & figures")
arrow(4.9, 21.0, 4.9, 18.0); arrow(15.1, 21.0, 15.1, 18.0); arrow(9.6, 15.8, 10.4, 15.8)
arrow(5.3, 13.6, 5.3, 12.7); arrow(10, 4.6, 10, 3.6)
save(fig, "fig6_architecture.png")
print("figures written to", FIG)
