"""Bonus analyses.

    python src/bonus.py        (run src/pipeline.py first)

1. Do night users order more during the day too?
   Naive comparison, then difference-in-differences against their own
   pre-launch behaviour, then the experiment as a clean causal check.
2. A 4-week night demand forecast per city, with a rolling-origin backtest
   to pick the model and size the prediction interval.
"""
import json
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import curve_fit
from statsmodels.tsa.holtwinters import ExponentialSmoothing

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "clean"
OUT = ROOT / "outputs"
HORIZON = 28


def con_():
    con = duckdb.connect()
    con.execute(f"CREATE VIEW o AS SELECT * FROM '{(CLEAN / 'orders_enriched.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW c AS SELECT * FROM '{(CLEAN / 'customers.parquet').as_posix()}'")
    return con


# --------------------------------------------------------------------------
# 1. Night users and day ordering
# --------------------------------------------------------------------------
def night_users_day_behaviour(con):
    u = con.execute(
        """
        WITH a AS (
            SELECT customer_id,
                   count(*) FILTER (WHERE NOT since_launch)                   AS day_pre,
                   count(*) FILTER (WHERE since_launch AND NOT is_night)      AS day_post,
                   count(*) FILTER (WHERE since_launch AND is_night)          AS night_post
            FROM o GROUP BY 1
        )
        SELECT c.customer_id, c.experiment_group, c.city,
               coalesce(day_pre, 0) AS day_pre, coalesce(day_post, 0) AS day_post,
               coalesce(night_post, 0) AS night_post
        FROM c LEFT JOIN a USING (customer_id)
        """
    ).df()
    u["segment"] = np.where(u.night_post > 0, "night user", "day-only user")
    u["delta"] = u.day_post - u.day_pre                # change in 8-week day orders
    u["intensity"] = pd.cut(u.night_post, [-1, 0, 1, 3, 6, 1000],
                            labels=["0 night orders", "1", "2-3", "4-6", "7+"])

    def summarise(g):
        return pd.Series(dict(
            users=len(g),
            day_orders_per_week_pre=g.day_pre.mean() / 8,
            day_orders_per_week_post=g.day_post.mean() / 8,
            change_per_week=g.delta.mean() / 8,
            night_orders_per_week_post=g.night_post.mean() / 8,
        ))

    seg = u.groupby("segment").apply(summarise, include_groups=False).reset_index()
    inten = u.groupby("intensity", observed=True).apply(summarise, include_groups=False).reset_index()

    a = u[u.segment == "night user"]
    b = u[u.segment == "day-only user"]
    # naive: post-period day orders, night users vs others
    naive = a.day_post.mean() / 8 - b.day_post.mean() / 8
    _, p_naive = stats.ttest_ind(a.day_post, b.day_post, equal_var=False)
    # pre-existing gap (selection)
    pre_gap = a.day_pre.mean() / 8 - b.day_pre.mean() / 8
    _, p_pre = stats.ttest_ind(a.day_pre, b.day_pre, equal_var=False)
    # difference-in-differences
    did = (a.delta.mean() - b.delta.mean()) / 8
    se = np.sqrt(a.delta.var(ddof=1) / len(a) + b.delta.var(ddof=1) / len(b)) / 8
    _, p_did = stats.ttest_ind(a.delta, b.delta, equal_var=False)

    # Experiment as an instrument: free delivery raised night orders at random.
    # If night ordering drives day ordering, the free arm should also show
    # more day orders. Wald/IV estimate = ITT on day orders / ITT on night orders.
    t = u[u.experiment_group == "free_delivery"]
    c = u[u.experiment_group == "control"]
    itt_day = t.day_post.mean() - c.day_post.mean()
    se_day = np.sqrt(t.day_post.var(ddof=1) / len(t) + c.day_post.var(ddof=1) / len(c))
    itt_night = t.night_post.mean() - c.night_post.mean()
    summary = dict(
        naive_gap_per_week=naive, naive_p=p_naive,
        pre_launch_gap_per_week=pre_gap, pre_launch_p=p_pre,
        did_per_week=did, did_ci_low=did - 1.96 * se, did_ci_high=did + 1.96 * se, did_p=p_did,
        itt_day_orders_8wk=itt_day, itt_day_ci_low=itt_day - 1.96 * se_day,
        itt_day_ci_high=itt_day + 1.96 * se_day,
        itt_night_orders_8wk=itt_night,
        iv_day_orders_per_extra_night_order=itt_day / itt_night,
        iv_ci_low=(itt_day - 1.96 * se_day) / itt_night,
        iv_ci_high=(itt_day + 1.96 * se_day) / itt_night,
        night_users=len(a), day_only_users=len(b),
    )
    seg.to_csv(OUT / "bonus_night_users_segments.csv", index=False)
    inten.to_csv(OUT / "bonus_night_users_intensity.csv", index=False)
    return seg, inten, summary


# --------------------------------------------------------------------------
# 2. Forecast
# --------------------------------------------------------------------------
def daily_series(con):
    d = con.execute(
        """
        SELECT order_date, city, experiment_group, count(*) AS orders
        FROM o WHERE since_launch AND is_night GROUP BY ALL
        """
    ).df()
    d["order_date"] = pd.to_datetime(d.order_date)
    return d


def f_snaive(y, h):
    return np.resize(y[-7:], h)


def f_mean14(y, h):
    return np.repeat(y[-14:].mean(), h)


def f_holt(y, h):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = ExponentialSmoothing(y, trend="add", damped_trend=True,
                                 initialization_method="estimated").fit()
    return np.asarray(m.forecast(h))


def _decay(t, a, b):
    return a * np.exp(-b * t)


def f_decay(yc, yt, h):
    """Structural model that uses what the experiment taught us.
    control arm  : flat at its trailing-28-day mean (no trend, no day-of-week
                   pattern in the data).
    free arm     : control level x (1 + lift), lift decaying exponentially
                   (fitted on 7-day blocks) - the novelty effect."""
    n = len(yc)
    level = yc[-28:].mean()
    ratio_users = 1.0                                  # arms are ~50/50
    k = n // 7
    wk_c = yc[: k * 7].reshape(k, 7).sum(axis=1)
    wk_t = yt[: k * 7].reshape(k, 7).sum(axis=1)
    lift = wk_t / wk_c - 1
    tmid = np.arange(k) * 7 + 3
    try:
        (a, b), _ = curve_fit(_decay, tmid, lift, p0=[0.4, 0.05], bounds=([0, 0], [2, 1]))
    except Exception:
        a, b = max(lift[-1], 0), 0.0
    fut = np.arange(n, n + h)
    fc = np.repeat(level, h)
    ft = level * ratio_users * (1 + _decay(fut, a, b))
    return fc + ft, (a, b)


MODELS = ["seasonal_naive_7d", "mean_last_14d", "holt_damped", "novelty_decay"]


def predict(model, yc, yt, h):
    y = yc + yt
    if model == "seasonal_naive_7d":
        return f_snaive(y, h)
    if model == "mean_last_14d":
        return f_mean14(y, h)
    if model == "holt_damped":
        return f_holt(y, h)
    return f_decay(yc, yt, h)[0]


def forecast(con):
    d = daily_series(con)
    piv = d.pivot_table(index="order_date", columns=["city", "experiment_group"],
                        values="orders", fill_value=0).sort_index()
    cities = sorted(d.city.unique())
    n = len(piv)

    # Rolling-origin backtest: train on the first k days, forecast the next 14.
    bt = []
    for origin in (28, 35, 42):
        for city in cities:
            yc = piv[(city, "control")].to_numpy(float)
            yt = piv[(city, "free_delivery")].to_numpy(float)
            actual = (yc + yt)[origin: origin + 14]
            for m in MODELS:
                pred = predict(m, yc[:origin], yt[:origin], 14)
                bt.append(dict(model=m, city=city, origin_day=origin,
                               mape_daily=100 * np.mean(np.abs(pred - actual) / actual),
                               wape=100 * np.abs(pred - actual).sum() / actual.sum(),
                               bias_pct=100 * (pred.sum() - actual.sum()) / actual.sum(),
                               resid_sd=np.std(pred - actual, ddof=1)))
    bt = pd.DataFrame(bt)
    score = (bt.groupby("model")
             .agg(wape=("wape", "mean"), mape_daily=("mape_daily", "mean"),
                  abs_total_error_pct=("bias_pct", lambda s: s.abs().mean()),
                  bias_pct=("bias_pct", "mean"))
             .sort_values("wape").reset_index())
    best = score.model.iloc[0]

    # Final fit on all 56 days, forecast 28 days.
    rows, params = [], {}
    fut_dates = pd.date_range(piv.index.max() + pd.Timedelta(days=1), periods=HORIZON)
    for city in cities:
        yc = piv[(city, "control")].to_numpy(float)
        yt = piv[(city, "free_delivery")].to_numpy(float)
        pred = predict(best, yc, yt, HORIZON)
        if best == "novelty_decay":
            params[city] = dict(zip(["lift_at_launch", "decay_per_day"], map(float, f_decay(yc, yt, 1)[1])))
        # 80% interval: Poisson noise + backtest model error for this city
        sd_model = bt[(bt.model == best) & (bt.city == city)].resid_sd.mean()
        sd = np.sqrt(np.maximum(pred, 1) + max(sd_model ** 2 - pred.mean(), 0))
        for dte, p, s in zip(fut_dates, pred, sd):
            rows.append(dict(date=dte.date(), city=city, forecast=p,
                             lo80=max(p - 1.2816 * s, 0), hi80=p + 1.2816 * s))
    fc = pd.DataFrame(rows)
    fc["week"] = (pd.to_datetime(fc.date) - pd.to_datetime(fut_dates[0])).dt.days // 7 + 1
    wk = fc.groupby(["week", "city"], as_index=False).forecast.sum()
    wk_tot = fc.groupby("week", as_index=False).forecast.sum().assign(city="All cities")
    weekly = pd.concat([wk, wk_tot]).pivot(index="week", columns="city", values="forecast").reset_index()

    hist = (d.groupby(["order_date", "city"], as_index=False).orders.sum()
            .rename(columns={"order_date": "date"}))
    hist["date"] = hist.date.dt.date
    bt.to_csv(OUT / "bonus_forecast_backtest.csv", index=False)
    score.to_csv(OUT / "bonus_forecast_model_scores.csv", index=False)
    fc.to_csv(OUT / "bonus_forecast_daily.csv", index=False)
    weekly.to_csv(OUT / "bonus_forecast_weekly.csv", index=False)
    hist.to_csv(OUT / "bonus_night_daily_history.csv", index=False)
    last4 = hist[pd.to_datetime(hist.date) > pd.to_datetime(hist.date).max() - pd.Timedelta(days=28)].orders.sum()
    return score, weekly, dict(best_model=best, params=params, history_days=n,
                               forecast_total_28d=float(fc.forecast.sum()),
                               last_28d_actual=float(last4),
                               forecast_start=str(fut_dates[0].date()), forecast_end=str(fut_dates[-1].date()))


def main():
    con = con_()
    pd.set_option("display.width", 250, "display.max_columns", 40, "display.float_format", "{:,.3f}".format)
    seg, inten, s1 = night_users_day_behaviour(con)
    score, weekly, s2 = forecast(con)
    (OUT / "bonus_summary.json").write_text(json.dumps(dict(night_users=s1, forecast=s2), indent=2), encoding="utf-8")
    print("== Night users: segments ==\n", seg.to_string(index=False))
    print("\n== By night intensity ==\n", inten.to_string(index=False))
    print("\n", json.dumps(s1, indent=1))
    print("\n== Forecast model scores (rolling-origin backtest) ==\n", score.to_string(index=False))
    print("\n== Weekly forecast ==\n", weekly.to_string(index=False))
    print("\n", json.dumps(s2, indent=1))


if __name__ == "__main__":
    main()
