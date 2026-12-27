"""Publication figures from research/results/benchmark_metrics.csv.

    python -m research.generate_figures [--metrics CSV] [--summary JSON] [--out paper/figures]

Writes 300-DPI PNGs sized for an IEEE two-column layout (3.5 in single column,
7.16 in double column). When summary_stats.json marks the run as synthetic,
every figure carries a "Synthetic data" note so it cannot be mistaken for
measured results.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from research.metrics import MOTIFS, WalletMetrics, confusion, has_motif, read_metrics_csv  # noqa: E402

DPI = 300
SINGLE_COL_IN = 3.5
DOUBLE_COL_IN = 7.16
COLORS = {"drainer": "#000000", "control": "#8c8c8c"}
HATCH = {"drainer": "", "control": "///"}
LABELS = {"drainer": "Drainer / phishing", "control": "Control"}
MIN_EXIT_MIN = 0.5
FIGURE_FILES = ("fig1_time_to_exit.png", "fig2_hop_depth.png", "fig3_motif_detection.png")

STYLE: dict[str, Any] = {
    "font.family": "serif",
    "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
    "font.size": 8,
    "axes.labelsize": 8,
    "axes.titlesize": 8,
    "legend.fontsize": 7,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "axes.linewidth": 0.6,
    "axes.edgecolor": "#000000",
    "axes.facecolor": "#ffffff",
    "figure.facecolor": "#ffffff",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.color": "#d9d9d9",
    "grid.linewidth": 0.4,
    "grid.linestyle": "-",
    "axes.axisbelow": True,
    "hatch.linewidth": 0.5,
    "savefig.dpi": DPI,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
}


def _note(fig: Figure, synthetic: bool) -> None:
    if synthetic:
        fig.text(0.005, 0.005, "Synthetic data", ha="left", va="bottom", fontsize=6, style="italic",
                 color="#555555")


def _group(rows: list[WalletMetrics], g: str) -> list[WalletMetrics]:
    return [r for r in rows if r.group == g]


def fig_time_to_exit(rows: list[WalletMetrics], path: Path, synthetic: bool) -> None:
    """ECDF of minutes from first seed outflow to the first CEX/bridge/mixer hit."""
    fig, ax = plt.subplots(figsize=(SINGLE_COL_IN, 2.3))
    styles = {"drainer": "-", "control": "--"}
    for g in ("drainer", "control"):
        sub = _group(rows, g)
        # an exit in the seed's very first outflow is 0 s; clip so it shows on the log axis
        mins = sorted(max(r.time_to_first_exit_sec / 60, MIN_EXIT_MIN) for r in sub
                      if r.time_to_first_exit_sec is not None)
        if not mins:
            continue
        # ECDF over the whole cohort: wallets that never exit keep the curve below 1
        ys = [(k + 1) / len(sub) for k in range(len(mins))]
        ax.step([mins[0]] + mins, [0.0] + ys, where="post", color=COLORS[g], linestyle=styles[g],
                linewidth=1.2, label=f"{LABELS[g]} ({len(mins)}/{len(sub)} exit)")
        med = mins[len(mins) // 2] if len(mins) % 2 else (mins[len(mins) // 2 - 1] + mins[len(mins) // 2]) / 2
        ax.axvline(med, color=COLORS[g], linestyle=":", linewidth=0.7)
    ax.set_xscale("log")
    ax.set_xlim(left=MIN_EXIT_MIN * 0.8)
    ax.set_xlabel(f"Time to first exit (minutes, log scale; ≤{MIN_EXIT_MIN:g} min clipped)")
    ax.set_ylabel("Fraction of wallets")
    ax.set_ylim(0, 1.02)
    ax.legend(loc="upper left", frameon=False)
    _note(fig, synthetic)
    fig.savefig(path)
    plt.close(fig)


def fig_hop_depth(rows: list[WalletMetrics], path: Path, synthetic: bool) -> None:
    """Share of wallets by hop depth at first exit (or deepest traced hop)."""
    fig, ax = plt.subplots(figsize=(SINGLE_COL_IN, 2.3))
    present = [r.max_hop_depth for r in rows]
    depths = list(range(min(present), max(present) + 1))
    width = 0.38
    for k, g in enumerate(("drainer", "control")):
        sub = _group(rows, g)
        shares = [sum(r.max_hop_depth == d for r in sub) / len(sub) if sub else 0 for d in depths]
        xs = [d + (k - 0.5) * width for d in depths]
        bars = ax.bar(xs, shares, width, color=COLORS[g] if g == "drainer" else "#ffffff",
                      edgecolor="#000000", hatch=HATCH[g], linewidth=0.6, label=f"{LABELS[g]} (n={len(sub)})")
        for b, s in zip(bars, shares):
            if s > 0:
                ax.text(b.get_x() + b.get_width() / 2, s + 0.015, f"{s:.0%}", ha="center", va="bottom", fontsize=6)
    ax.set_xticks(depths)
    ax.set_xlabel("Hop depth at first exit / deepest outflow hop")
    ax.set_ylabel("Fraction of wallets")
    ax.set_ylim(0, 1.1)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False)
    _note(fig, synthetic)
    fig.savefig(path)
    plt.close(fig)


def fig_motif_detection(rows: list[WalletMetrics], path: Path, synthetic: bool, threshold: int) -> None:
    """(a) share of wallets per detected motif; (b) precision / recall / F1 at the threshold."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(DOUBLE_COL_IN, 2.4), gridspec_kw={"width_ratios": [2.1, 1]})
    motifs = list(MOTIFS)
    width = 0.38
    for k, g in enumerate(("drainer", "control")):
        sub = _group(rows, g)
        shares = [sum(has_motif(r, m) for r in sub) / len(sub) if sub else 0 for m in motifs]
        xs = [i + (k - 0.5) * width for i in range(len(motifs))]
        bars = ax1.bar(xs, shares, width, color=COLORS[g] if g == "drainer" else "#ffffff",
                       edgecolor="#000000", hatch=HATCH[g], linewidth=0.6, label=f"{LABELS[g]} (n={len(sub)})")
        for b, s in zip(bars, shares):
            ax1.text(b.get_x() + b.get_width() / 2, s + 0.015, f"{s:.0%}", ha="center", va="bottom", fontsize=6)
    ax1.set_xticks(range(len(motifs)))
    ax1.set_xticklabels([MOTIFS[m].replace(" ", "\n", 1) for m in motifs])
    ax1.set_ylabel("Wallets with ≥1 finding")
    ax1.set_ylim(0, 1.1)
    ax1.set_title("(a) Heuristic firing rate", loc="left")
    ax1.legend(loc="upper right", frameon=False)

    c = confusion(rows)
    names, vals = ["Precision", "Recall", "F1"], [c["precision"], c["recall"], c["f1"]]
    bars = ax2.bar(names, vals, 0.55, color=["#000000", "#595959", "#a6a6a6"], edgecolor="#000000", linewidth=0.6)
    for b, v in zip(bars, vals):
        ax2.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.2f}", ha="center", va="bottom", fontsize=7)
    ax2.set_ylim(0, 1.1)
    ax2.set_title(f"(b) Detection at risk ≥ {threshold}", loc="left")
    ax2.text(0.98, 0.97, f"TP {c['tp']}  FP {c['fp']}\nFN {c['fn']}  TN {c['tn']}", transform=ax2.transAxes,
             ha="right", va="top", fontsize=6.5, family="monospace")
    fig.tight_layout(w_pad=2.0)
    _note(fig, synthetic)
    fig.savefig(path)
    plt.close(fig)


SWEEP_FIGURE = "fig4_threshold_sweep.png"
TUNE_JSON = Path("research/results/live_tune_v3.json")


def fig_threshold_sweep(tune: dict[str, Any], path: Path) -> None:
    """Precision, recall, F1 and false-positive rate vs. threshold on the LIVE TUNE split."""
    sweep = tune["threshold_sweep"]
    xs = [s["threshold"] for s in sweep]
    fig, ax = plt.subplots(figsize=(SINGLE_COL_IN, 2.4))
    for key, label, style in (("precision", "Precision", "-"), ("recall", "Recall", "--"),
                              ("f1", "F1", "-."), ("false_positive_rate", "False-positive rate", ":")):
        ax.plot(xs, [s[key] for s in sweep], style, color="#000000" if key != "false_positive_rate" else "#8c8c8c",
                linewidth=1.0, label=label)
    t = int(tune["threshold"])
    ax.axvline(t, color="#8c8c8c", linewidth=0.6)
    ax.text(t + 1, 0.98, f"chosen: {t}", fontsize=6, va="top")
    ax.set_xlabel("Risk-score threshold")
    ax.set_ylim(0, 1.02)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False, ncol=4, fontsize=6,
              handlelength=1.8, columnspacing=0.8)
    n = tune["groups"]["drainer"]["n"] + tune["groups"]["control"]["n"]
    ax.set_title(f"Live data, tune split only (n={n})", fontsize=6, style="italic", color="#555555",
                 loc="right", pad=14)
    fig.savefig(path)
    plt.close(fig)


def generate(metrics: Path, summary: Path | None, out_dir: Path) -> list[Path]:
    rows = read_metrics_csv(metrics)
    if not rows:
        raise ValueError(f"{metrics} has no rows")
    synthetic, threshold = True, 25
    if summary is not None and summary.exists():
        meta = json.loads(summary.read_text(encoding="utf-8")).get("meta", {})
        synthetic = bool(meta.get("synthetic", True))
        threshold = int(meta.get("detection_threshold", threshold))
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / f for f in FIGURE_FILES]
    with plt.rc_context(STYLE):
        fig_time_to_exit(rows, paths[0], synthetic)
        fig_hop_depth(rows, paths[1], synthetic)
        fig_motif_detection(rows, paths[2], synthetic, threshold)
        if TUNE_JSON.exists():
            paths.append(out_dir / SWEEP_FIGURE)
            fig_threshold_sweep(json.loads(TUNE_JSON.read_text(encoding="utf-8")), paths[-1])
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--metrics", type=Path, default=Path("research/results/benchmark_metrics.csv"))
    parser.add_argument("--summary", type=Path, default=Path("research/results/summary_stats.json"))
    parser.add_argument("--out", type=Path, default=Path("paper/figures"))
    args = parser.parse_args(argv)
    for p in generate(args.metrics, args.summary, args.out):
        print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
