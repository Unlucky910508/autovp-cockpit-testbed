"""
AutoVP-inspired IC interference analysis.

Loads one CSV per scenario, computes summary statistics, and generates four plots:
  1. Bar chart  — avg interval + jitter across scenarios
  2. Bar chart  — deadline miss rate across scenarios
  3. Line chart — frame interval over time: Sc1 vs Sc3 overlay
  4. Box plot   — frame interval distribution per scenario

Usage:
  python3 analysis/analyze.py                        # auto-detects latest run per scenario
  python3 analysis/analyze.py --results <dir>        # specify results directory
"""

import csv
import statistics
import argparse
import pathlib
import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
DEADLINE_MS   = 36.0
SCENARIO_META = {
    1: {"label": "Sc1\nBaseline",       "color": "#4CAF50"},
    2: {"label": "Sc2\nNormal Cockpit", "color": "#2196F3"},
    3: {"label": "Sc3\nHeavy Load",     "color": "#F44336"},
    4: {"label": "Sc4\nIsolation",      "color": "#FF9800"},
}


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def find_latest_csv(results_dir: pathlib.Path, scenario: int) -> pathlib.Path:
    prefix = f"scenario{scenario}_"
    candidates = sorted(results_dir.glob(f"{prefix}*/ic_metrics.csv"), reverse=True)
    if not candidates:
        print(f"[analyze] WARNING: no CSV found for Scenario {scenario} in {results_dir}")
        return None
    return candidates[0]


def load_csv(path: pathlib.Path) -> dict:
    intervals, latencies, misses, timestamps = [], [], [], []
    with open(path) as f:
        for row in csv.DictReader(f):
            intervals.append(float(row["frame_interval_ms"]))
            latencies.append(float(row["latency_ms"]))
            misses.append(int(row["deadline_miss"]))
            timestamps.append(float(row["timestamp_s"]))
    # Normalise timestamps to seconds-from-start
    t0 = timestamps[0]
    elapsed = [t - t0 for t in timestamps]
    return dict(intervals=intervals, latencies=latencies,
                misses=misses, elapsed=elapsed, path=path)


def summarise(data: dict) -> dict:
    iv = data["intervals"]
    n  = len(iv)
    sorted_iv = sorted(iv)
    return dict(
        n           = n,
        fps         = 1000 / statistics.mean(iv),
        avg         = statistics.mean(iv),
        jitter      = statistics.stdev(iv),
        p95         = sorted_iv[int(n * 0.95)],
        p99         = sorted_iv[int(n * 0.99)],
        miss_n      = sum(data["misses"]),
        miss_rate   = sum(data["misses"]) / n * 100,
        avg_latency = statistics.mean(data["latencies"]),
    )


# ---------------------------------------------------------------------------
# Plot 1 — Avg interval + jitter bar chart
# ---------------------------------------------------------------------------
def plot_interval_jitter(summaries: dict, out: pathlib.Path):
    fig, ax = plt.subplots(figsize=(8, 5))
    sc_ids = sorted(summaries)
    labels = [SCENARIO_META[s]["label"] for s in sc_ids]
    colors = [SCENARIO_META[s]["color"] for s in sc_ids]
    avgs   = [summaries[s]["avg"]    for s in sc_ids]
    jitters= [summaries[s]["jitter"] for s in sc_ids]

    x = np.arange(len(sc_ids))
    bars = ax.bar(x, avgs, width=0.5, color=colors, alpha=0.85,
                  yerr=jitters, capsize=6, error_kw=dict(elinewidth=1.5))

    ax.axhline(DEADLINE_MS, color="red", linestyle="--", linewidth=1.2,
               label=f"Deadline ({DEADLINE_MS} ms)")
    ax.axhline(1000/30, color="gray", linestyle=":", linewidth=1,
               label="Target interval (33.33 ms)")

    for bar, avg, j in zip(bars, avgs, jitters):
        ax.text(bar.get_x() + bar.get_width()/2, avg + j + 0.1,
                f"{avg:.2f}ms\n±{j:.3f}", ha="center", va="bottom", fontsize=8)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel("Frame Interval (ms)")
    ax.set_title("IC Avg Frame Interval ± Jitter per Scenario")
    ax.set_ylim(32, DEADLINE_MS + 2)
    ax.legend(fontsize=9)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"[analyze] Saved: {out}")


# ---------------------------------------------------------------------------
# Plot 2 — Deadline miss rate bar chart
# ---------------------------------------------------------------------------
def plot_miss_rate(summaries: dict, out: pathlib.Path):
    fig, ax = plt.subplots(figsize=(8, 5))
    sc_ids  = sorted(summaries)
    labels  = [SCENARIO_META[s]["label"] for s in sc_ids]
    colors  = [SCENARIO_META[s]["color"] for s in sc_ids]
    rates   = [summaries[s]["miss_rate"] for s in sc_ids]
    counts  = [summaries[s]["miss_n"]    for s in sc_ids]

    x    = np.arange(len(sc_ids))
    bars = ax.bar(x, rates, width=0.5, color=colors, alpha=0.85)

    for bar, rate, n in zip(bars, rates, counts):
        label = f"{rate:.2f}%\n({n} frames)" if rate > 0 else "0%"
        ax.text(bar.get_x() + bar.get_width()/2,
                max(rate + 0.05, 0.1),
                label, ha="center", va="bottom", fontsize=9)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel("Deadline Miss Rate (%)")
    ax.set_title(f"IC Deadline Miss Rate per Scenario  (deadline = {DEADLINE_MS} ms)")
    ax.set_ylim(0, max(rates) * 1.4 + 0.5)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"[analyze] Saved: {out}")


# ---------------------------------------------------------------------------
# Plot 3 — Frame interval over time: Sc1 vs Sc3
# ---------------------------------------------------------------------------
def plot_interval_timeline(data: dict, out: pathlib.Path):
    fig, ax = plt.subplots(figsize=(12, 4))

    for sc, alpha, lw in [(1, 0.7, 0.8), (3, 0.8, 0.8)]:
        if sc not in data:
            continue
        d = data[sc]
        # Downsample to at most 2000 points for readability
        step = max(1, len(d["elapsed"]) // 2000)
        t  = d["elapsed"][::step]
        iv = d["intervals"][::step]
        ax.plot(t, iv, color=SCENARIO_META[sc]["color"],
                alpha=alpha, linewidth=lw,
                label=f"Sc{sc} {SCENARIO_META[sc]['label'].replace(chr(10),' ')}")

    ax.axhline(DEADLINE_MS, color="red", linestyle="--", linewidth=1.2,
               label=f"Deadline ({DEADLINE_MS} ms)")
    ax.axhline(1000/30, color="gray", linestyle=":", linewidth=1,
               label="Target (33.33 ms)")

    ax.set_xlabel("Elapsed Time (s)")
    ax.set_ylabel("Frame Interval (ms)")
    ax.set_title("IC Frame Interval Over Time — Baseline vs Heavy Load")
    ax.legend(fontsize=9)
    ax.set_ylim(30, DEADLINE_MS + 3)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"[analyze] Saved: {out}")


# ---------------------------------------------------------------------------
# Plot 4 — Box plot of frame interval distribution
# ---------------------------------------------------------------------------
def plot_boxplot(data: dict, out: pathlib.Path):
    fig, ax = plt.subplots(figsize=(8, 5))
    sc_ids  = sorted(data)
    labels  = [SCENARIO_META[s]["label"] for s in sc_ids]
    colors  = [SCENARIO_META[s]["color"] for s in sc_ids]
    series  = [data[s]["intervals"]      for s in sc_ids]

    bp = ax.boxplot(series, patch_artist=True, notch=False,
                    showfliers=True, flierprops=dict(marker=".", markersize=2, alpha=0.3))

    for patch, color in zip(bp["boxes"], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.7)

    ax.axhline(DEADLINE_MS, color="red", linestyle="--", linewidth=1.2,
               label=f"Deadline ({DEADLINE_MS} ms)")
    ax.axhline(1000/30, color="gray", linestyle=":", linewidth=1,
               label="Target (33.33 ms)")

    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel("Frame Interval (ms)")
    ax.set_title("IC Frame Interval Distribution per Scenario")
    ax.set_ylim(32, DEADLINE_MS + 4)
    ax.legend(fontsize=9)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"[analyze] Saved: {out}")


# ---------------------------------------------------------------------------
# Summary table
# ---------------------------------------------------------------------------
def print_table(summaries: dict):
    print(f"\n{'='*68}")
    print("  SUMMARY TABLE")
    print(f"{'='*68}")
    hdr = f"  {'Metric':<24} {'Sc1':>9} {'Sc2':>9} {'Sc3':>9} {'Sc4':>9}"
    print(hdr)
    print(f"  {'-'*64}")
    rows = [
        ("Frames",         "n",          "{:.0f}"),
        ("Avg FPS",        "fps",        "{:.2f}"),
        ("Avg interval ms","avg",        "{:.3f}"),
        ("Jitter stdev ms","jitter",     "{:.3f}"),
        ("p99 interval ms","p99",        "{:.3f}"),
        ("Avg latency ms", "avg_latency","{:.3f}"),
        ("Deadline miss %" ,"miss_rate", "{:.2f}"),
        ("Deadline miss n", "miss_n",    "{:.0f}"),
    ]
    for name, key, fmt in rows:
        vals = [fmt.format(summaries[s][key]) for s in [1,2,3,4] if s in summaries]
        print(f"  {name:<24} " + "  ".join(f"{v:>9}" for v in vals))
    print()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", default=None,
                        help="Path to results directory (default: ../results)")
    args = parser.parse_args()

    script_dir  = pathlib.Path(__file__).parent
    results_dir = pathlib.Path(args.results) if args.results else script_dir.parent / "results"
    figures_dir = script_dir / "figures"
    figures_dir.mkdir(exist_ok=True)

    print(f"[analyze] Results dir : {results_dir}")
    print(f"[analyze] Figures dir : {figures_dir}")

    # Load data
    raw, summaries = {}, {}
    for sc in [1, 2, 3, 4]:
        csv_path = find_latest_csv(results_dir, sc)
        if csv_path:
            print(f"[analyze] Loading Sc{sc}: {csv_path.parent.name}")
            raw[sc]       = load_csv(csv_path)
            summaries[sc] = summarise(raw[sc])

    if not summaries:
        print("[analyze] No data found. Run scenarios first.")
        sys.exit(1)

    print_table(summaries)

    # Generate plots
    plot_interval_jitter(summaries, figures_dir / "01_interval_jitter.png")
    plot_miss_rate(summaries,       figures_dir / "02_deadline_miss_rate.png")
    plot_interval_timeline(raw,     figures_dir / "03_interval_timeline.png")
    plot_boxplot(raw,               figures_dir / "04_interval_boxplot.png")

    print(f"\n[analyze] All figures saved to {figures_dir}/")


if __name__ == "__main__":
    main()
