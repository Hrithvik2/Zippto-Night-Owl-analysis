"""Zippto Night Owl - dashboard.

    streamlit run app/dashboard.py

Reads the parquet files written by src/pipeline.py (and the CSVs written by
src/experiment.py, src/unit_economics.py, src/bonus.py). Every KPI is computed
live from the cleaned order table with the sidebar filters applied.
"""
import re
from pathlib import Path

import duckdb
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ask import safe, to_sql

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "clean"
OUT = ROOT / "outputs"

# Validated categorical palette (fixed order; colour follows the entity)
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
CITY_COLOR = {"Bengaluru": BLUE, "Mumbai": ORANGE, "Gurugram": AQUA, "Hyderabad": YELLOW}
GROUP_COLOR = {"free_delivery": BLUE, "control": ORANGE}
PERIOD_COLOR = {"Night": BLUE, "Day": ORANGE}
GOOD, BAD = "#006c10", "#dc3c3d"

st.set_page_config(page_title="Zippto Night Owl", page_icon="🌙", layout="wide")


# ----------------------------------------------------------------------------
# Data
# ----------------------------------------------------------------------------
@st.cache_resource
def db():
    con = duckdb.connect()
    con.execute(f"CREATE TABLE orders AS SELECT *, CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period, "
                f"substr(hour_band, 4) AS band FROM '{(CLEAN / 'orders_enriched.parquet').as_posix()}'")
    con.execute(f"CREATE TABLE store_nights AS SELECT * FROM '{(CLEAN / 'store_nights.parquet').as_posix()}'")
    con.execute(f"CREATE TABLE customers AS SELECT * FROM '{(CLEAN / 'customers.parquet').as_posix()}'")
    return con


def q(sql, params=None):
    return db().cursor().execute(sql, params or []).df()


@st.cache_data
def csv(name):
    return pd.read_csv(OUT / name)


def style(fig, height=340, ytitle=None, xtitle=None, legend=True):
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=30, b=10),
        paper_bgcolor="white", plot_bgcolor="white",
        font=dict(color=INK, size=13), hovermode="x unified", showlegend=legend,
        legend=dict(orientation="h", y=1.12, x=0, font=dict(color=INK2)),
    )
    fig.update_xaxes(showgrid=False, linecolor=AXIS, tickfont=dict(color=INK2), title=xtitle)
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=AXIS, tickfont=dict(color=INK2), title=ytitle)
    return fig


def inr(x, dec=0):
    if x is None or pd.isna(x):
        return "-"
    a = abs(x)
    if a >= 1e7:
        s = f"{a / 1e7:,.2f} Cr"
    elif a >= 1e5:
        s = f"{a / 1e5:,.2f} L"
    else:
        s = f"{a:,.{dec}f}"
    return ("-" if x < 0 else "") + "₹" + s


# KPI block shared by every aggregation. contribution_margin already carries
# the night store cost (INR 2,300 per store-night spread over that store-night's
# orders; there are no empty store-nights, so the allocation is exact).
KPI = """
    count(*)                                             AS orders,
    sum(gmv)                                             AS gmv,
    sum(gmv) - sum(refund_amount)                        AS net_gmv,
    avg(gmv)                                             AS aov,
    avg(net_revenue)                                     AS net_revenue_per_order,
    avg(cm_before_store)                                 AS cm_before_store_per_order,
    avg(contribution_margin)                             AS margin_per_order,
    sum(contribution_margin)                             AS margin_total,
    100.0 * avg(CAST(on_time AS INT))                    AS on_time_pct,
    100.0 * sum(refund_amount) / sum(gmv)                AS refund_rate_pct,
    count(DISTINCT customer_id)                          AS customers
"""


def kpis(where, params, by=None):
    g = f"{by}, " if by else ""
    df = q(f"SELECT {g}{KPI} FROM orders WHERE {where} {'GROUP BY ' + by + ' ORDER BY ' + by if by else ''}", params)
    rep = q(
        f"""SELECT {g}100.0 * count(*) FILTER (WHERE n >= 2) / count(*) AS repeat_rate_pct
            FROM (SELECT {g}customer_id, count(*) AS n FROM orders WHERE {where}
                  GROUP BY {g}customer_id) {'GROUP BY ' + by if by else ''}""", params)
    return df.merge(rep, on=[b.strip() for b in by.split(',')]) if by else pd.concat([df, rep], axis=1)


# ----------------------------------------------------------------------------
# Sidebar filters
# ----------------------------------------------------------------------------
meta = q("SELECT min(week_no) a, max(week_no) b FROM orders").iloc[0]
bands = q("SELECT DISTINCT hour_band FROM orders ORDER BY 1").hour_band.tolist()

st.sidebar.title("🌙 Night Owl")
st.sidebar.caption("Filters apply to the Overview and Drill-down tabs.")
f_city = st.sidebar.multiselect("City", list(CITY_COLOR), default=list(CITY_COLOR))
f_band = st.sidebar.multiselect("Hour band (IST)", bands, default=bands, format_func=lambda s: s[3:])
f_week = st.sidebar.slider("Week (1 = 3 Aug 2026, night launch = week 9)",
                           int(meta.a), int(meta.b), (9, int(meta.b)))
f_group = st.sidebar.multiselect("Experiment group", ["free_delivery", "control"],
                                 default=["free_delivery", "control"])
st.sidebar.caption(
    "Cleaned data: delivered orders only, duplicates and test orders removed, "
    "all timestamps in IST. Night = 00:00-04:00 IST.")

where = ("city IN (SELECT unnest(?)) AND hour_band IN (SELECT unnest(?)) "
         "AND week_no BETWEEN ? AND ? AND experiment_group IN (SELECT unnest(?))")
params = [f_city, f_band, f_week[0], f_week[1], f_group]

st.title("Zippto Night Owl: do nights burn cash or build a habit?")
tabs = st.tabs(["Overview", "Drill-down", "Unit economics", "Experiment", "Forecast",
                "Data quality", "Ask the data"])

# ----------------------------------------------------------------------------
# Overview
# ----------------------------------------------------------------------------
with tabs[0]:
    k = kpis(where, params).iloc[0]
    HAS_DATA = bool(k.orders)
    if not HAS_DATA:
        st.warning("No orders match these filters. Pick at least one city, hour band and experiment group.")
    if HAS_DATA:
        c = st.columns(6)
        c[0].metric("Orders", f"{int(k.orders):,}")
        c[1].metric("GMV", inr(k.gmv))
        c[2].metric("AOV", inr(k.aov))
        c[3].metric("Margin / order", inr(k.margin_per_order, 2))
        c[4].metric("Repeat rate", f"{k.repeat_rate_pct:.1f}%", help="Customers with 2+ orders within the filtered set")
        c[5].metric("On-time", f"{k.on_time_pct:.1f}%", help="delivered_minutes <= promised_minutes")
        st.caption(
            f"Net GMV {inr(k.net_gmv)} · refund rate {k.refund_rate_pct:.2f}% · total contribution margin "
            f"{inr(k.margin_total)} · {int(k.customers):,} customers. Margin = 22% × (GMV − discount) + delivery fee "
            "− rider − packaging − night store cost.")

        metric_opts = {
            "Orders": "orders", "GMV": "gmv", "AOV": "aov", "Margin per order": "margin_per_order",
            "Total margin": "margin_total", "Repeat rate %": "repeat_rate_pct", "On-time %": "on_time_pct",
        }
        l, r = st.columns([1, 3])
        m_label = l.selectbox("Metric", list(metric_opts), index=3)
        split = l.radio("Split by", ["Night vs day", "City", "Experiment group", "Hour band"], index=0)
        m = metric_opts[m_label]
        split_sql = {"Night vs day": "period", "City": "city",
                     "Experiment group": "experiment_group", "Hour band": "band"}[split]
        cmap = {"Night vs day": PERIOD_COLOR, "City": CITY_COLOR, "Experiment group": GROUP_COLOR}.get(split)

        wk = kpis(where, params, by=f"week_no, {split_sql}").rename(columns={split_sql: "split"})
        fig = go.Figure()
        fallback = [BLUE, ORANGE, AQUA, YELLOW, "#ee7fac"]
        for i, (name, g) in enumerate(wk.groupby("split", sort=True)):
            col = cmap[name] if cmap and name in cmap else fallback[i % 5]
            fig.add_trace(go.Scatter(x=g.week_no, y=g[m], name=name, mode="lines+markers",
                                     line=dict(color=col, width=2), marker=dict(size=8)))
        if f_week[0] < 9 <= f_week[1]:
            fig.add_vline(x=9, line_dash="dot", line_color=AXIS, annotation_text="night launch",
                          annotation_font_color=INK2)
        if m in ("margin_per_order", "margin_total"):
            fig.add_hline(y=0, line_color=AXIS)
        r.plotly_chart(style(fig, ytitle=m_label, xtitle="Week"), use_container_width=True)

        st.subheader("By hour band and city")
        hb = kpis(where, params, by="hour_band, city")
        hb["hour_band"] = hb.hour_band.str[3:]
        show = hb[["hour_band", "city", "orders", "gmv", "aov", "margin_per_order", "margin_total",
                   "repeat_rate_pct", "on_time_pct", "refund_rate_pct"]]
        st.dataframe(
            show, hide_index=True, use_container_width=True,
            column_config={
                "hour_band": "Hour band", "city": "City",
                "orders": st.column_config.NumberColumn("Orders", format="localized"),
                "gmv": st.column_config.NumberColumn("GMV ₹", format="localized"),
                "aov": st.column_config.NumberColumn("AOV ₹", format="%.2f"),
                "margin_per_order": st.column_config.NumberColumn("Margin / order ₹", format="%.2f"),
                "margin_total": st.column_config.NumberColumn("Total margin ₹", format="localized"),
                "repeat_rate_pct": st.column_config.NumberColumn("Repeat %", format="%.1f"),
                "on_time_pct": st.column_config.NumberColumn("On-time %", format="%.1f"),
                "refund_rate_pct": st.column_config.NumberColumn("Refund %", format="%.2f"),
            })

# ----------------------------------------------------------------------------
# Drill-down: city -> store -> day -> orders
# ----------------------------------------------------------------------------
COLS = {
    "orders": st.column_config.NumberColumn("Orders", format="localized"),
    "gmv": st.column_config.NumberColumn("GMV ₹", format="localized"),
    "aov": st.column_config.NumberColumn("AOV ₹", format="%.2f"),
    "margin_per_order": st.column_config.NumberColumn("Margin / order ₹", format="%.2f"),
    "margin_total": st.column_config.NumberColumn("Total margin ₹", format="localized"),
    "repeat_rate_pct": st.column_config.NumberColumn("Repeat %", format="%.1f"),
    "on_time_pct": st.column_config.NumberColumn("On-time %", format="%.1f"),
}
SHOW = ["orders", "gmv", "aov", "margin_per_order", "margin_total", "repeat_rate_pct", "on_time_pct"]


def pick(df, key_col, key):
    ev = st.dataframe(df[[key_col] + SHOW], hide_index=True, use_container_width=True,
                      on_select="rerun", selection_mode="single-row", key=key, column_config=COLS)
    rows = ev.selection.rows if ev and ev.selection else []
    return df.iloc[rows[0]][key_col] if rows else None


with tabs[1]:
    st.caption("Click a row to drill: city → store → day → individual orders. Sidebar filters apply at every level.")
    st.markdown("**1. City**")
    city = pick(kpis(where, params, by="city"), "city", "dd_city") if HAS_DATA else None
    if city:
        st.markdown(f"**2. Stores in {city}**")
        w2, p2 = where + " AND city = ?", params + [city]
        store = pick(kpis(w2, p2, by="store_id"), "store_id", "dd_store")
        if store:
            st.markdown(f"**3. {store} by day**")
            w3, p3 = w2 + " AND store_id = ?", p2 + [store]
            daily = kpis(w3, p3, by="order_date")
            fig = go.Figure(go.Bar(x=daily.order_date, y=daily.margin_total,
                                   marker_color=[BLUE if v >= 0 else ORANGE for v in daily.margin_total],
                                   hovertemplate="%{x|%d %b}: ₹%{y:,.0f}<extra></extra>"))
            fig.add_hline(y=0, line_color=AXIS)
            st.plotly_chart(style(fig, height=260, ytitle="Total margin ₹ per day", legend=False),
                            use_container_width=True)
            daily["order_date"] = pd.to_datetime(daily.order_date).dt.date
            day = pick(daily, "order_date", "dd_day")
            if day:
                st.markdown(f"**4. Orders at {store} on {day}**")
                st.dataframe(q(
                    f"""SELECT order_id, created_at_ist, substr(hour_band, 4) AS hour_band, experiment_group,
                               gmv, discount, delivery_fee, promo_code, net_revenue, rider_cost,
                               round(store_cost_alloc, 2) AS store_cost, round(contribution_margin, 2) AS margin,
                               promised_minutes, delivered_minutes, on_time, refund_amount
                        FROM orders WHERE {w3} AND order_date = ? ORDER BY created_at_ist""", p3 + [day]),
                    hide_index=True, use_container_width=True)

# ----------------------------------------------------------------------------
# Unit economics
# ----------------------------------------------------------------------------
with tabs[2]:
    st.caption("Since launch (28 Sep - 22 Nov 2026), all cities and groups. Not affected by the sidebar filters.")
    nd = csv("ue_night_day.csv").set_index("period")
    c1, c2 = st.columns(2)
    for col, per in ((c1, "night"), (c2, "day")):
        r = nd.loc[per]
        steps = [("GMV", r.gmv, "absolute"), ("Discount", -r.discount, "relative"),
                 ("COGS (78%)", -(r.gmv - r.discount) * 0.78, "relative"),
                 ("Delivery fee", r.delivery_fee, "relative"), ("Net revenue", 0, "total"),
                 ("Rider", -r.rider_cost, "relative"), ("Packaging", -r.packaging_cost, "relative"),
                 ("Store (night)", -r.store_cost, "relative"), ("Contribution margin", 0, "total")]
        fig = go.Figure(go.Waterfall(
            x=[s[0] for s in steps], y=[s[1] for s in steps], measure=[s[2] for s in steps],
            increasing=dict(marker_color=BLUE), decreasing=dict(marker_color=ORANGE),
            totals=dict(marker_color="#666666"), connector=dict(line=dict(color=GRID)),
            hovertemplate="%{x}: ₹%{y:,.2f}<extra></extra>"))
        col.markdown(f"**{per.title()} order: ₹{r.gmv:,.0f} GMV → ₹{r.contribution_margin:,.2f} margin** "
                     f"({int(r.orders):,} orders)")
        col.plotly_chart(style(fig, height=360, ytitle="₹ per order", legend=False), use_container_width=True)

    st.subheader("Contribution margin per order: hour band × city")
    bc = csv("ue_band_city.csv")
    piv = bc.assign(hour_band=bc.hour_band.str[3:]).pivot(index="hour_band", columns="city",
                                                          values="contribution_margin")[list(CITY_COLOR)]
    piv = piv.loc[[b[3:] for b in bands]]
    st.dataframe(piv.style.format("₹{:,.2f}").map(lambda v: f"color: {BAD if v < 0 else INK}"),
                 use_container_width=True)

    st.subheader("Why nights lose money: not enough orders per store-night")
    cs = csv("ue_city_scenarios.csv")
    fig = go.Figure()
    fig.add_trace(go.Bar(x=cs.city, y=cs.orders_per_store_night_actual, name="Actual orders per store-night",
                         marker_color=BLUE, hovertemplate="%{y:.1f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=cs.city, y=cs.breakeven_orders_per_store_night_paid, mode="markers",
                             name="Break-even if every order pays the ₹25 fee",
                             marker=dict(symbol="line-ew", size=60, line=dict(color=INK, width=3)),
                             hovertemplate="%{y:.1f}<extra></extra>"))
    st.plotly_chart(style(fig, height=320, ytitle="Night orders per store per night"), use_container_width=True)
    st.caption("A night store costs ₹2,300 a night. A paid night order leaves about ₹62 before that cost, "
               "so a store needs roughly 37 night orders to pay for itself. Bengaluru clears it; Mumbai is on the line; "
               "Gurugram and Hyderabad do about 21-23.")

    st.subheader("Scenarios (8 observed weeks)")
    sc = csv("ue_scenarios.csv")
    st.dataframe(sc[["scenario", "night_orders", "contribution_margin", "cm_per_order", "cm_per_week", "assumption"]],
                 hide_index=True, use_container_width=True, column_config={
                     "scenario": st.column_config.TextColumn("Scenario", width="large"),
                     "night_orders": st.column_config.NumberColumn("Night orders", format="%.0f"),
                     "contribution_margin": st.column_config.NumberColumn("Margin ₹ (8 wk)", format="localized"),
                     "cm_per_order": st.column_config.NumberColumn("Margin / order ₹", format="%.2f"),
                     "cm_per_week": st.column_config.NumberColumn("Margin ₹ / week", format="localized"),
                     "assumption": st.column_config.TextColumn("Assumption", width="large")})

# ----------------------------------------------------------------------------
# Experiment
# ----------------------------------------------------------------------------
with tabs[3]:
    st.caption("Free night delivery (₹0) vs control (₹25). 42,000 users randomised on 28 Sep 2026. "
               "Intention-to-treat: every assigned user counts, including those who never ordered at night.")
    wk = csv("exp_weekly.csv")
    eff = csv("exp_effects.csv")
    c1, c2 = st.columns(2)
    fig = go.Figure()
    for g in ("free_delivery", "control"):
        fig.add_trace(go.Scatter(x=wk.weeks_since_launch, y=wk[g], name=g, mode="lines+markers",
                                 line=dict(color=GROUP_COLOR[g], width=2), marker=dict(size=8)))
    c1.markdown("**Night orders per assigned user, by week**")
    c1.plotly_chart(style(fig, ytitle="Orders per user per week", xtitle="Weeks since launch"),
                    use_container_width=True)
    fig = go.Figure(go.Scatter(
        x=wk.weeks_since_launch, y=wk.lift_pct, mode="lines+markers", name="Lift",
        line=dict(color=BLUE, width=2), marker=dict(size=8),
        error_y=dict(type="data", symmetric=False, array=wk.lift_ci_high - wk.lift_pct,
                     arrayminus=wk.lift_pct - wk.lift_ci_low, color=AXIS, thickness=1.5),
        hovertemplate="week %{x}: %{y:.1f}%<extra></extra>"))
    fig.add_hline(y=0, line_color=INK2)
    c2.markdown("**Lift vs control, with 95% CI: the novelty effect**")
    c2.plotly_chart(style(fig, ytitle="Lift %", xtitle="Weeks since launch", legend=False),
                    use_container_width=True)

    st.subheader("Effects over the 8 weeks")
    e = eff.copy()
    e["95% CI (diff)"] = e.apply(lambda r: f"[{r.ci_low:,.4g}, {r.ci_high:,.4g}]", axis=1)
    e["Lift % [95% CI]"] = e.apply(
        lambda r: f"{r.lift_pct:+.1f}% [{r.lift_ci_low:+.1f}, {r.lift_ci_high:+.1f}]", axis=1)
    e["p"] = e.p_value.map(lambda p: "<0.0001" if p < 1e-4 else f"{p:.4f}")
    st.dataframe(e[["metric", "unit", "free_delivery", "control", "diff", "95% CI (diff)", "Lift % [95% CI]",
                    "p", "test"]], hide_index=True, use_container_width=True,
                 column_config={"metric": st.column_config.TextColumn("Metric", width="large"),
                                "free_delivery": st.column_config.NumberColumn("Free delivery", format="%.4f"),
                                "control": st.column_config.NumberColumn("Control", format="%.4f"),
                                "diff": st.column_config.NumberColumn("Diff", format="%.4f")})
    c1, c2 = st.columns(2)
    c1.subheader("Randomisation check")
    c1.dataframe(csv("exp_randomisation.csv"), hide_index=True, use_container_width=True)
    c2.subheader("Lift by city")
    c2.dataframe(csv("exp_city.csv"), hide_index=True, use_container_width=True)

# ----------------------------------------------------------------------------
# Forecast
# ----------------------------------------------------------------------------
with tabs[4]:
    hist, fc = csv("bonus_night_daily_history.csv"), csv("bonus_forecast_daily.csv")
    st.caption("Night orders per day, next 28 days. Model chosen by a rolling-origin backtest; "
               "the band is an 80% prediction interval. Assumes the current fee mix continues.")
    sel = st.radio("City", ["All cities"] + list(CITY_COLOR), horizontal=True)
    if sel == "All cities":
        h = hist.groupby("date", as_index=False).orders.sum()
        f = fc.groupby("date", as_index=False)[["forecast"]].sum()
        # independent city errors: add variances
        v = fc.assign(v=((fc.hi80 - fc.forecast) / 1.2816) ** 2).groupby("date", as_index=False).v.sum()
        f["lo80"], f["hi80"] = f.forecast - 1.2816 * v.v ** 0.5, f.forecast + 1.2816 * v.v ** 0.5
    else:
        h, f = hist[hist.city == sel], fc[fc.city == sel]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=f.date, y=f.hi80, line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=f.date, y=f.lo80, line=dict(width=0), fill="tonexty",
                             fillcolor="rgba(37,125,224,0.15)", name="80% interval", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=h.date, y=h.orders, name="Actual", line=dict(color=INK2, width=2)))
    fig.add_trace(go.Scatter(x=f.date, y=f.forecast, name="Forecast", line=dict(color=BLUE, width=2, dash="dash")))
    st.plotly_chart(style(fig, height=380, ytitle="Night orders per day"), use_container_width=True)
    c1, c2 = st.columns(2)
    c1.markdown("**Weekly forecast**")
    c1.dataframe(csv("bonus_forecast_weekly.csv").round(0), hide_index=True, use_container_width=True)
    c2.markdown("**Backtest (lower is better)**")
    c2.dataframe(csv("bonus_forecast_model_scores.csv").round(2), hide_index=True, use_container_width=True)

# ----------------------------------------------------------------------------
# Data quality
# ----------------------------------------------------------------------------
with tabs[5]:
    st.caption("Every cleaning step, in the order it was applied, with counts before and after.")
    st.dataframe(csv("dq_log.csv"), hide_index=True, use_container_width=True, column_config={
        "issue": st.column_config.TextColumn("Issue", width="medium"),
        "fix": st.column_config.TextColumn("Fix", width="large"),
        "evidence": st.column_config.TextColumn("Evidence / impact", width="large")})

# ----------------------------------------------------------------------------
# Ask the data: rule-based question -> SQL (no LLM, so no invented numbers)
# ----------------------------------------------------------------------------
with tabs[6]:
    st.caption(
        "Type a question in plain English. It is translated to SQL by transparent rules (no LLM), "
        "run on the cleaned order table, and the SQL is shown so you can check it. "
        "Defaults to orders since launch unless you say 'all weeks' or 'before launch'.")
    examples = ["Margin per order night vs day by city", "On-time night vs day",
                "Which city has the lowest margin for night orders", "Night orders by week by experiment group",
                "Repeat rate for night orders by city", "Net GMV by city", "AOV by hour band in Mumbai"]
    ex = st.selectbox("Examples", [""] + examples, key="ask_ex", format_func=lambda x: x or "Pick an example…")
    question = st.text_input("Question", value=ex or "", placeholder="e.g. refund rate night vs day in Bengaluru")
    if question:
        sql = to_sql(question)
        with st.expander("Generated SQL (editable)", expanded=True):
            sql = st.text_area("SQL", sql, height=170, label_visibility="collapsed")
        if not safe(sql):
            st.error("Only a single read-only SELECT on the orders, store_nights and customers tables is allowed.")
        else:
            try:
                res = q(sql)
                st.dataframe(res, hide_index=True, use_container_width=True)
                num = [c for c in res.columns if pd.api.types.is_numeric_dtype(res[c]) and c not in
                       ("orders", "week_no", "hour_ist", "customers")] or \
                      [c for c in res.columns if c in ("orders", "customers")]
                if 1 < len(res) <= 60 and num and len(res.columns) >= 2:
                    x, y = res.columns[0], num[0]
                    fig = go.Figure()
                    if len(res.columns) >= 3 and not pd.api.types.is_numeric_dtype(res[res.columns[1]]):
                        for i, (name, g) in enumerate(res.groupby(res.columns[1], sort=True)):
                            colr = {**CITY_COLOR, **GROUP_COLOR, "night": BLUE, "day": ORANGE}.get(
                                name, [BLUE, ORANGE, AQUA, YELLOW, "#ee7fac"][i % 5])
                            fig.add_trace(go.Bar(x=g[x].astype(str), y=g[y], name=str(name), marker_color=colr))
                    else:
                        fig.add_trace(go.Bar(x=res[x].astype(str), y=res[y], marker_color=BLUE, name=y))
                    fig.update_layout(barmode="group", bargap=0.25)
                    st.plotly_chart(style(fig, height=320, ytitle=y), use_container_width=True)
            except Exception as err:  # noqa: BLE001
                st.error(f"Query failed: {err}")
