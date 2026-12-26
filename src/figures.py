"""Static figures for the PDF report.    python src/figures.py"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT, FIG = ROOT / "outputs", ROOT / "reports" / "figures"
BLUE, ORANGE, INK, INK2, GRID, AXIS = "#257de0", "#f47230", "#191919", "#666666", "#e7e7e7", "#c2c2c2"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "axes.axisbelow": True, "figure.dpi": 160, "savefig.bbox": "tight", "axes.titlesize": 11,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "text.color": INK,
})


def waterfall():
    nd = pd.read_csv(OUT / "ue_night_day.csv").set_index("period")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    for ax, per in zip(axes, ("night", "day")):
        r = nd.loc[per]
        steps = [("Net\nrevenue", r.net_revenue, None), ("Rider", -r.rider_cost, ORANGE),
                 ("Packaging", -r.packaging_cost, ORANGE), ("Night\nstore", -r.store_cost, ORANGE)]
        run = 0
        for i, (lab, v, col) in enumerate(steps):
            if col is None:
                ax.bar(i, v, color=INK2, width=0.6)
                run = v
                ax.text(i, v + 3, f"{v:,.0f}", ha="center", fontsize=9)
            else:
                ax.bar(i, v, bottom=run, color=col, width=0.6)
                if abs(v) > 0.5:
                    ax.text(i, max(run, run + v) + 3, f"{v:,.0f}", ha="center", fontsize=9)
                run += v
        ax.bar(len(steps), run, color=BLUE, width=0.6)
        ax.text(len(steps), max(run, 0) + 3, f"{run:,.2f}", ha="center", fontsize=9, fontweight="bold")
        ax.axhline(0, color=AXIS, lw=1)
        ax.set_xticks(range(len(steps) + 1), [s[0] for s in steps] + ["Contribution\nmargin"])
        ax.set_title(f"{per.title()} order, GMV ₹{r.gmv:,.0f}", pad=10)
        ax.set_ylim(-30, 160)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("₹ per order")
    fig.savefig(FIG / "margin_waterfall.png")
    plt.close(fig)


def density():
    cs = pd.read_csv(OUT / "ue_city_scenarios.csv").set_index("city").loc[["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]]
    fig, ax = plt.subplots(figsize=(6.2, 3.4))
    ax.bar(cs.index, cs.orders_per_store_night_actual, color=BLUE, width=0.55, label="Actual night orders per store-night")
    be = cs.breakeven_orders_per_store_night_paid.mean()
    ax.axhline(be, color=INK, lw=1.5, ls="--", label=f"Break-even at ₹25 fee (about {be:.0f})")
    for i, (v, m) in enumerate(zip(cs.orders_per_store_night_actual, cs.cm_per_order_actual)):
        ax.text(i, v + 1, f"{v:.0f} orders\n-₹{abs(m):,.2f}/order", ha="center", fontsize=9)
    ax.set_ylim(0, 58)
    ax.set_ylabel("Night orders per store per night")
    ax.set_title("Night margin is a density problem")
    ax.grid(axis="x", visible=False)
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    fig.savefig(FIG / "store_density.png")
    plt.close(fig)


def novelty():
    wk = pd.read_csv(OUT / "exp_weekly.csv")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4))
    ax = axes[0]
    ax.plot(wk.weeks_since_launch, wk.free_delivery, color=BLUE, lw=2, marker="o", label="Free delivery")
    ax.plot(wk.weeks_since_launch, wk.control, color=ORANGE, lw=2, marker="o", label="Control (₹25 fee)")
    ax.set_title("Night orders per assigned user per week")
    ax.set_xlabel("Weeks since launch")
    ax.legend(frameon=False, fontsize=9)
    ax = axes[1]
    ax.errorbar(wk.weeks_since_launch, wk.lift_pct,
                yerr=[wk.lift_pct - wk.lift_ci_low, wk.lift_ci_high - wk.lift_pct],
                color=BLUE, lw=2, marker="o", ecolor=AXIS, capsize=3)
    ax.axhline(0, color=INK2, lw=1)
    for x, y in ((1, wk.lift_pct.iloc[0]), (8, wk.lift_pct.iloc[-1])):
        ax.annotate(f"{round(y) + 0:+.0f}%", (x, y), textcoords="offset points", xytext=(8, 6), fontsize=9)
    ax.set_title("Lift vs control (95% CI)")
    ax.set_xlabel("Weeks since launch")
    ax.set_ylabel("%")
    fig.savefig(FIG / "novelty.png")
    plt.close(fig)


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    waterfall(), density(), novelty()
    print("figures written to", FIG)
