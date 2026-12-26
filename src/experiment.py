"""M4 - Experiment readout: night free delivery vs control.

    python src/experiment.py        (run src/pipeline.py first)

Unit of randomisation = customer, so every test is done on a per-customer
table (42,000 rows, one per assigned user, zeros included). Order-level
metrics (AOV, margin per order) are ratios of per-user sums and get a
user-level (cluster) bootstrap, never an order-level t-test.

Outputs (outputs/):
    exp_randomisation.csv   SRM + covariate balance
    exp_effects.csv         effect, 95% CI, p-value per metric
    exp_weekly.csv          week-by-week lift (novelty check)
    exp_city.csv            lift by city
    exp_summary.json        headline numbers used in the report
"""
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "clean"
OUT = ROOT / "outputs"
SEED = 20260928
N_BOOT = 2000
T, C = "free_delivery", "control"


def load():
    con = duckdb.connect()
    con.execute(f"CREATE VIEW o AS SELECT * FROM '{(CLEAN / 'orders_enriched.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW c AS SELECT * FROM '{(CLEAN / 'customers.parquet').as_posix()}'")
    users = con.execute(
        """
        WITH agg AS (
            SELECT customer_id,
                -- pre-period covariates (weeks 1-8, before assignment)
                count(*) FILTER (WHERE NOT since_launch)                         AS pre_orders,
                coalesce(sum(gmv) FILTER (WHERE NOT since_launch), 0)            AS pre_gmv,
                coalesce(sum(cm_before_store) FILTER (WHERE NOT since_launch), 0) AS pre_cm,
                count(*) FILTER (WHERE NOT since_launch AND hour_ist >= 22)      AS pre_late_orders,
                -- post-period outcomes
                count(*) FILTER (WHERE since_launch AND is_night)                AS night_orders,
                coalesce(sum(gmv) FILTER (WHERE since_launch AND is_night), 0)   AS night_gmv,
                coalesce(sum(discount) FILTER (WHERE since_launch AND is_night), 0) AS night_discount,
                coalesce(sum(cm_before_store) FILTER (WHERE since_launch AND is_night), 0) AS night_cm,
                coalesce(sum(contribution_margin) FILTER (WHERE since_launch AND is_night), 0) AS night_cm_loaded,
                coalesce(sum(refund_amount) FILTER (WHERE since_launch AND is_night), 0) AS night_refund,
                count(*) FILTER (WHERE since_launch AND NOT is_night)            AS day_orders,
                coalesce(sum(cm_before_store) FILTER (WHERE since_launch AND NOT is_night), 0) AS day_cm,
                count(*) FILTER (WHERE since_launch AND hour_ist >= 22)          AS late_orders
            FROM o GROUP BY 1
        )
        SELECT c.customer_id, c.experiment_group, c.city,
               date_diff('day', c.signup_date, DATE '2026-09-28') AS tenure_days,
               coalesce(a.pre_orders, 0) AS pre_orders, coalesce(a.pre_gmv, 0) AS pre_gmv,
               coalesce(a.pre_cm, 0) AS pre_cm, coalesce(a.pre_late_orders, 0) AS pre_late_orders,
               coalesce(a.night_orders, 0) AS night_orders, coalesce(a.night_gmv, 0) AS night_gmv,
               coalesce(a.night_discount, 0) AS night_discount,
               coalesce(a.night_cm, 0) AS night_cm, coalesce(a.night_cm_loaded, 0) AS night_cm_loaded,
               coalesce(a.night_refund, 0) AS night_refund,
               coalesce(a.day_orders, 0) AS day_orders, coalesce(a.day_cm, 0) AS day_cm,
               coalesce(a.late_orders, 0) AS late_orders
        FROM c LEFT JOIN agg a USING (customer_id)
        ORDER BY c.customer_id
        """
    ).df()
    users["converted"] = (users["night_orders"] > 0).astype(float)
    users["repeat"] = (users["night_orders"] >= 2).astype(float)
    users["total_cm"] = users["night_cm"] + users["day_cm"]
    users["all_orders"] = users["night_orders"] + users["day_orders"]

    weekly = con.execute(
        """
        SELECT customer_id, week_no, count(*) AS night_orders
        FROM o WHERE since_launch AND is_night GROUP BY 1, 2
        """
    ).df()
    return users, weekly


# --------------------------------------------------------------------------
# Randomisation checks
# --------------------------------------------------------------------------
def randomisation(users):
    rows = []
    n_t = int((users.experiment_group == T).sum())
    n_c = int((users.experiment_group == C).sum())
    chi, p = stats.chisquare([n_t, n_c])
    rows.append(dict(check="Sample ratio (expected 50/50)", free_delivery=n_t, control=n_c,
                     diff=n_t - n_c, std_diff=np.nan, p_value=p, test="chi-square, 1 df"))

    t, c = users[users.experiment_group == T], users[users.experiment_group == C]
    for col, label in [
        ("tenure_days", "Tenure at launch (days)"),
        ("pre_orders", "Pre-launch orders per user (wk 1-8)"),
        ("pre_gmv", "Pre-launch GMV per user"),
        ("pre_cm", "Pre-launch margin per user"),
        ("pre_late_orders", "Pre-launch 22:00-24:00 orders per user"),
    ]:
        a, b = t[col].to_numpy(float), c[col].to_numpy(float)
        _, p = stats.ttest_ind(a, b, equal_var=False)
        smd = (a.mean() - b.mean()) / np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2)
        rows.append(dict(check=label, free_delivery=a.mean(), control=b.mean(),
                         diff=a.mean() - b.mean(), std_diff=smd, p_value=p, test="Welch t"))

    a = (t.pre_orders > 0).mean()
    b = (c.pre_orders > 0).mean()
    _, p = _prop_test((t.pre_orders > 0).sum(), len(t), (c.pre_orders > 0).sum(), len(c))
    rows.append(dict(check="Share active pre-launch", free_delivery=a, control=b, diff=a - b,
                     std_diff=np.nan, p_value=p, test="2-proportion z"))

    ct = pd.crosstab(users.city, users.experiment_group)
    chi, p, dof, _ = stats.chi2_contingency(ct)
    rows.append(dict(check="City mix", free_delivery=np.nan, control=np.nan, diff=np.nan,
                     std_diff=np.nan, p_value=p, test=f"chi-square, {dof} df"))
    for city in ct.index:
        share_t = ct.loc[city, T] / ct[T].sum()
        share_c = ct.loc[city, C] / ct[C].sum()
        rows.append(dict(check=f"  share in {city}", free_delivery=share_t, control=share_c,
                         diff=share_t - share_c, std_diff=np.nan, p_value=np.nan, test=""))
    return pd.DataFrame(rows)


def _prop_test(x1, n1, x2, n2):
    p1, p2 = x1 / n1, x2 / n2
    pp = (x1 + x2) / (n1 + n2)
    z = (p1 - p2) / np.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n2))
    return z, 2 * stats.norm.sf(abs(z))


# --------------------------------------------------------------------------
# Effects: bootstrap over users for CIs, analytic tests for p-values
# --------------------------------------------------------------------------
def _boot_indices(n, rng):
    return rng.integers(0, n, size=(N_BOOT, n))


def effect(users, num, den=None, label="", unit="", kind="mean", idx_cache=None):
    """Difference T - C in mean(num) (den=None) or in sum(num)/sum(den).

    CI: percentile bootstrap resampling users within arm.
    p-value: Welch t for per-user means, 2-proportion z for binary,
             delta-method z for ratios.
    """
    t, c = users[users.experiment_group == T], users[users.experiment_group == C]
    tn, cn = t[num].to_numpy(float), c[num].to_numpy(float)
    it, ic = idx_cache
    if den is None:
        est_t, est_c = tn.mean(), cn.mean()
        bt, bc = tn[it].mean(axis=1), cn[ic].mean(axis=1)
        if kind == "prop":
            _, p = _prop_test(tn.sum(), len(tn), cn.sum(), len(cn))
            test = "2-proportion z"
        else:
            _, p = stats.ttest_ind(tn, cn, equal_var=False)
            test = "Welch t"
    else:
        td, cd = t[den].to_numpy(float), c[den].to_numpy(float)
        est_t, est_c = tn.sum() / td.sum(), cn.sum() / cd.sum()
        bt = tn[it].sum(axis=1) / td[it].sum(axis=1)
        bc = cn[ic].sum(axis=1) / cd[ic].sum(axis=1)

        def lin_var(n_, d_, r):  # delta-method variance of a ratio of means
            lin = (n_ - r * d_) / d_.mean()
            return lin.var(ddof=1) / len(lin)

        se = np.sqrt(lin_var(tn, td, est_t) + lin_var(cn, cd, est_c))
        z = (est_t - est_c) / se
        p = 2 * stats.norm.sf(abs(z))
        test = "delta-method z (clustered by user)"
    diff = est_t - est_c
    lo, hi = np.percentile(bt - bc, [2.5, 97.5])
    llo, lhi = np.percentile(bt / bc - 1, [2.5, 97.5])
    return dict(metric=label, unit=unit, free_delivery=est_t, control=est_c, diff=diff,
                ci_low=lo, ci_high=hi, lift_pct=100 * (est_t / est_c - 1),
                lift_ci_low=100 * llo, lift_ci_high=100 * lhi, p_value=p, test=test)


def effects(users, rng):
    t_n = int((users.experiment_group == T).sum())
    c_n = int((users.experiment_group == C).sum())
    cache = (_boot_indices(t_n, rng), _boot_indices(c_n, rng))
    e = lambda *a, **k: effect(users, *a, idx_cache=cache, **k)  # noqa: E731
    rows = [
        e("converted", label="Conversion: users with >=1 night order", unit="share", kind="prop"),
        e("night_orders", label="Frequency: night orders per assigned user", unit="orders"),
        e("night_orders", "converted", label="Frequency: night orders per night buyer", unit="orders"),
        e("repeat", "converted", label="Night repeat rate (2+ orders | >=1)", unit="share"),
        e("night_gmv", "night_orders", label="AOV: GMV per night order", unit="INR"),
        e("night_gmv", label="Night GMV per assigned user", unit="INR"),
        e("night_cm", "night_orders", label="Margin per night order (before store cost)", unit="INR"),
        e("night_cm", label="Night margin per assigned user (before store cost)", unit="INR"),
        e("night_refund", "night_gmv", label="Night refund rate", unit="share"),
        e("day_orders", label="Day orders per assigned user (cannibalisation check)", unit="orders"),
        e("late_orders", label="22:00-24:00 orders per assigned user (timing-shift check)", unit="orders"),
        e("total_cm", label="Total margin per assigned user, night + day (before store cost)", unit="INR"),
    ]
    df = pd.DataFrame(rows)
    # Holm correction across the four pre-declared primary metrics
    primary = df.index[[0, 1, 4, 7]]
    order = df.loc[primary, "p_value"].sort_values()
    adj, running = {}, 0.0
    for rank, (i, p) in enumerate(order.items()):
        running = max(running, min(1.0, p * (len(order) - rank)))
        adj[i] = running
    df["p_holm_primary"] = pd.Series(adj)
    return df


def cuped(users):
    """Variance reduction with pre-launch order count as covariate."""
    y, x = users.night_orders.to_numpy(float), users.pre_orders.to_numpy(float)
    theta = np.cov(y, x)[0, 1] / x.var(ddof=1)
    adj = y - theta * (x - x.mean())
    is_t = (users.experiment_group == T).to_numpy()
    a, b = adj[is_t], adj[~is_t]
    se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    raw_se = np.sqrt(y[is_t].var(ddof=1) / is_t.sum() + y[~is_t].var(ddof=1) / (~is_t).sum())
    d = a.mean() - b.mean()
    return dict(diff=d, ci_low=d - 1.96 * se, ci_high=d + 1.96 * se,
                p_value=2 * stats.norm.sf(abs(d / se)), theta=theta,
                variance_reduction_pct=100 * (1 - (se / raw_se) ** 2))


def regression_adjusted(users):
    """Robustness: the balance table shows two small imbalances (tenure and
    share active pre-launch). Re-estimate the frequency effect controlling
    for them. If the answer moves, the imbalance matters; it does not."""
    d = users.assign(treat=(users.experiment_group == T).astype(int),
                     pre_active=(users.pre_orders > 0).astype(int))
    out = {}
    for y in ["night_orders", "converted", "total_cm"]:
        m = smf.ols(f"{y} ~ treat + tenure_days + pre_active + pre_orders + city", data=d).fit(cov_type="HC1")
        out[y] = dict(diff=float(m.params["treat"]), ci_low=float(m.conf_int().loc["treat", 0]),
                      ci_high=float(m.conf_int().loc["treat", 1]), p_value=float(m.pvalues["treat"]))
    return out


# --------------------------------------------------------------------------
# Novelty: does the lift hold week by week?
# --------------------------------------------------------------------------
def novelty(users, weekly):
    weeks = sorted(weekly.week_no.unique())
    base = users[["customer_id", "experiment_group"]]
    panel = (
        base.assign(k=1).merge(pd.DataFrame({"week_no": weeks, "k": 1}), on="k").drop(columns="k")
        .merge(weekly, on=["customer_id", "week_no"], how="left").fillna({"night_orders": 0})
    )
    panel["treat"] = (panel.experiment_group == T).astype(int)
    panel["active"] = (panel.night_orders > 0).astype(float)
    panel["wk"] = panel.week_no - min(weeks)          # 0..7 = weeks since launch

    rows = []
    for w in weeks:
        p = panel[panel.week_no == w]
        a, b = p[p.treat == 1].night_orders.to_numpy(), p[p.treat == 0].night_orders.to_numpy()
        d = a.mean() - b.mean()
        se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
        # CI for the ratio via delta method on log scale
        se_log = np.sqrt(a.var(ddof=1) / len(a) / a.mean() ** 2 + b.var(ddof=1) / len(b) / b.mean() ** 2)
        lift = a.mean() / b.mean() - 1
        _, pv = stats.ttest_ind(a, b, equal_var=False)
        aa, ab = p[p.treat == 1].active, p[p.treat == 0].active
        rows.append(dict(
            week_no=int(w), weeks_since_launch=int(w - min(weeks) + 1),
            free_delivery=a.mean(), control=b.mean(), diff=d,
            diff_ci_low=d - 1.96 * se, diff_ci_high=d + 1.96 * se,
            lift_pct=100 * lift,
            lift_ci_low=100 * (np.exp(np.log1p(lift) - 1.96 * se_log) - 1),
            lift_ci_high=100 * (np.exp(np.log1p(lift) + 1.96 * se_log) - 1),
            p_value=pv,
            active_free_delivery=aa.mean(), active_control=ab.mean(),
        ))
    wk = pd.DataFrame(rows)

    # Trend test: treat x week interaction, SEs clustered on customer
    m = smf.ols("night_orders ~ treat * wk", data=panel).fit(
        cov_type="cluster", cov_kwds={"groups": panel.customer_id.astype("category").cat.codes}
    )
    trend = dict(
        week1_effect=float(m.params["treat"]), week1_p=float(m.pvalues["treat"]),
        slope_per_week=float(m.params["treat:wk"]),
        slope_ci_low=float(m.conf_int().loc["treat:wk", 0]),
        slope_ci_high=float(m.conf_int().loc["treat:wk", 1]),
        slope_p=float(m.pvalues["treat:wk"]),
        control_slope_per_week=float(m.params["wk"]), control_slope_p=float(m.pvalues["wk"]),
    )

    # First 4 weeks vs last 4 weeks
    halves = {}
    for name, sel in [("first4", panel.wk < 4), ("last4", panel.wk >= 4), ("last2", panel.wk >= 6)]:
        u = panel[sel].groupby(["customer_id", "treat"], as_index=False).night_orders.sum()
        a, b = u[u.treat == 1].night_orders.to_numpy(), u[u.treat == 0].night_orders.to_numpy()
        d = a.mean() - b.mean()
        se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
        se_log = np.sqrt(a.var(ddof=1) / len(a) / a.mean() ** 2 + b.var(ddof=1) / len(b) / b.mean() ** 2)
        lift = a.mean() / b.mean() - 1
        halves[name] = dict(
            lift_pct=100 * lift,
            lift_ci_low=100 * (np.exp(np.log1p(lift) - 1.96 * se_log) - 1),
            lift_ci_high=100 * (np.exp(np.log1p(lift) + 1.96 * se_log) - 1),
            p_value=float(stats.ttest_ind(a, b, equal_var=False)[1]),
        )
    return wk, trend, halves


def by_city(users):
    rows = []
    for city, g in users.groupby("city"):
        a = g[g.experiment_group == T].night_orders.to_numpy(float)
        b = g[g.experiment_group == C].night_orders.to_numpy(float)
        se_log = np.sqrt(a.var(ddof=1) / len(a) / a.mean() ** 2 + b.var(ddof=1) / len(b) / b.mean() ** 2)
        lift = a.mean() / b.mean() - 1
        rows.append(dict(city=city, users_free=len(a), users_control=len(b),
                         free_delivery=a.mean(), control=b.mean(), lift_pct=100 * lift,
                         lift_ci_low=100 * (np.exp(np.log1p(lift) - 1.96 * se_log) - 1),
                         lift_ci_high=100 * (np.exp(np.log1p(lift) + 1.96 * se_log) - 1),
                         p_value=stats.ttest_ind(a, b, equal_var=False)[1]))
    return pd.DataFrame(rows)


def main():
    rng = np.random.default_rng(SEED)
    users, weekly = load()
    rand = randomisation(users)
    eff = effects(users, rng)
    cu = cuped(users)
    adj = regression_adjusted(users)
    wk, trend, halves = novelty(users, weekly)
    city = by_city(users)

    rand.to_csv(OUT / "exp_randomisation.csv", index=False)
    eff.to_csv(OUT / "exp_effects.csv", index=False)
    wk.to_csv(OUT / "exp_weekly.csv", index=False)
    city.to_csv(OUT / "exp_city.csv", index=False)
    users.to_parquet(CLEAN / "user_experiment.parquet", index=False)

    # What the fee waiver cost: INR 25 on every free-arm night order
    t = users[users.experiment_group == T]
    summary = dict(
        cuped=cu, regression_adjusted=adj, trend=trend, halves=halves,
        fee_waived_inr=float(25 * t.night_orders.sum()),
        free_arm_night_orders=int(t.night_orders.sum()),
        n_boot=N_BOOT, seed=SEED,
    )
    (OUT / "exp_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    pd.set_option("display.width", 250, "display.max_columns", 30, "display.float_format", "{:,.4f}".format)
    print("== Randomisation ==\n", rand.to_string(index=False))
    print("\n== Effects ==\n", eff.to_string(index=False))
    print("\n== CUPED ==\n", json.dumps(cu, indent=1))
    print("\n== Regression adjusted ==\n", json.dumps(adj, indent=1))
    print("\n== Weekly ==\n", wk.to_string(index=False))
    print("\n== Trend ==\n", json.dumps(trend, indent=1), "\n", json.dumps(halves, indent=1))
    print("\n== City ==\n", city.to_string(index=False))


if __name__ == "__main__":
    main()
