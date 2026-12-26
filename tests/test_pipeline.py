"""Checks that the SQL pipeline is right, by recomputing the answers a second,
independent way (pandas straight from the raw CSV) and by asserting invariants
that only hold if the cleaning is correct.

    pytest -q
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app"))
import pipeline  # noqa: E402

RAW = ROOT / "data" / "raw"
LAUNCH = pd.Timestamp("2026-09-28")
CITY = {"bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru", "mumbai": "Mumbai",
        "bombay": "Mumbai", "gurugram": "Gurugram", "gurgaon": "Gurugram", "hyderabad": "Hyderabad",
        "hyd": "Hyderabad"}


@pytest.fixture(scope="module")
def con():
    return pipeline.build(pipeline.connect())


@pytest.fixture(scope="module")
def ans(con):
    return {qid: con.execute(sql).df() for qid, _, sql in pipeline.parse_answer_blocks()}


@pytest.fixture(scope="module")
def pdf():
    """Independent pandas re-implementation of the cleaning."""
    o = pd.read_csv(RAW / "orders.csv", dtype=str, keep_default_na=False)
    utc = o.created_at.str.endswith("Z")
    ts = pd.to_datetime(o.created_at.str.replace("T", " ").str.rstrip("Z"))
    o["ts"] = ts.where(~utc, ts + pd.Timedelta(hours=5, minutes=30))
    o["is_utc"] = utc
    o["city"] = o.city.str.strip().str.lower().map(CITY)
    for c in ("gmv", "discount", "delivery_fee"):
        o[c] = o[c].astype(float)
    raw_n = len(o)
    d = o.drop_duplicates("order_id")
    d = d[d.is_test != "True"]
    ref = d[d.status == "REFUNDED"].assign(order_id=lambda x: x.order_id.str.replace("-R", "", regex=False))
    dl = d[d.status == "DELIVERED"].merge(
        ref.groupby("order_id").gmv.sum().mul(-1).rename("refund"), on="order_id", how="left").fillna({"refund": 0})
    dl["night"] = dl.ts.dt.hour < 4
    dl["post"] = dl.ts >= LAUNCH
    dl["on_time"] = dl.delivered_minutes.astype(float) <= dl.promised_minutes.astype(float)
    rider = pd.read_csv(RAW / "cost_rider_by_hour.csv").set_index("hour").rider_cost_per_order
    cost = json.loads((RAW / "cost_sheet.json").read_text(encoding="utf-8"))
    dl["cm0"] = (cost["gross_margin_on_goods"] * (dl.gmv - dl.discount) + dl.delivery_fee
                 - dl.ts.dt.hour.map(rider) - cost["packaging_cost_per_order"])
    return dict(raw=o, raw_n=raw_n, dedup_n=o.order_id.nunique(), dl=dl, cost=cost)


def test_city_mapping_is_total(pdf):
    assert pdf["raw"].city.notna().all()
    assert pdf["raw"].city.nunique() == 4


def test_no_night_orders_before_launch_and_no_orders_4_to_6(con):
    """Only true if the UTC rows were shifted correctly: nights did not exist
    before launch and the app is closed 04:00-06:00."""
    n, m = con.execute("SELECT count(*) FILTER (WHERE is_night AND NOT since_launch), "
                       "count(*) FILTER (WHERE hour_ist IN (4, 5)) FROM orders_clean").fetchone()
    assert n == 0 and m == 0


def test_night_orders_only_at_night_enabled_stores(con):
    assert con.execute("SELECT count(*) FROM orders_clean WHERE is_night AND NOT night_enabled").fetchone()[0] == 0


def test_order_city_matches_store_and_customer_city(con):
    assert con.execute(
        "SELECT count(*) FROM orders_clean o JOIN raw_stores s USING (store_id) "
        "JOIN raw_customers c USING (customer_id) WHERE o.city <> s.city OR o.city <> c.city").fetchone()[0] == 0


def test_duplicates_are_lossless(con):
    """Every duplicated order_id is identical on all business fields."""
    assert con.execute(
        """SELECT count(*) FROM (SELECT order_id FROM stg_typed GROUP BY 1
           HAVING count(DISTINCT (customer_id, store_id, city, created_at_ist, status, gmv, discount,
                                  delivery_fee, promised_minutes, delivered_minutes, is_test)) > 1)""").fetchone()[0] == 0


def test_refunds_link_one_to_one(con):
    n, matched, over = con.execute(
        "SELECT count(*), count(o.order_id), count(*) FILTER (WHERE r.refund_amount > o.gmv + 0.005) "
        "FROM refunds_clean r LEFT JOIN orders_clean o USING (order_id)").fetchone()
    assert n == matched and over == 0
    assert con.execute("SELECT count(*) - count(DISTINCT order_id) FROM refunds_clean").fetchone()[0] == 0


def test_store_cost_allocation_reconciles_to_the_calendar_grid(con):
    grid, nights, stores, empty = con.execute(
        "SELECT sum(store_night_cost), count(DISTINCT night_date), count(DISTINCT store_id), "
        "count(*) FILTER (WHERE night_orders = 0) FROM store_nights").fetchone()
    alloc = con.execute("SELECT sum(store_cost_alloc) FROM orders_enriched").fetchone()[0]
    assert (nights, stores) == (56, 16) and grid == 56 * 16 * 2300
    assert empty == 0 and abs(alloc - grid) < 1e-6


def test_q1_q10_q11(ans, pdf):
    assert ans["Q1"].delivered_orders[0] == len(pdf["dl"]) == 316981
    assert ans["Q10"].duplicate_rows_removed[0] == pdf["raw_n"] - pdf["dedup_n"] == 3702
    assert ans["Q11"].utc_rows[0] == pdf["raw"].is_utc.sum() == 102224


def test_q2_q3_q4_q5_q9(ans, pdf):
    p = pdf["dl"][pdf["dl"].post]
    net = (p.groupby("city").gmv.sum() - p.groupby("city").refund.sum()).sort_values(ascending=False)
    assert list(ans["Q2"].city) == list(net.index)
    assert np.allclose(ans["Q2"].net_gmv, net.values, atol=0.01)
    assert ans["Q3"].night_share_pct[0] == round(100 * p.night.mean(), 2)
    for per, flag in (("night", True), ("day", False)):
        g = p[p.night == flag]
        assert ans["Q4"].set_index("period").aov_gmv[per] == round(g.gmv.mean(), 2)
        assert ans["Q5"].set_index("period").on_time_pct[per] == round(100 * g.on_time.mean(), 2)
        assert ans["Q9"].set_index("period").refund_rate_pct[per] == round(100 * g.refund.sum() / g.gmv.sum(), 2)


def test_q6_q7_margin(ans, pdf):
    p = pdf["dl"][pdf["dl"].post]
    stores = pd.read_csv(RAW / "stores.csv")
    nights = (p[p.night].ts.dt.normalize().max() - LAUNCH).days + 1
    cost = pdf["cost"]["night_store_cost_per_store_per_night_inr"]
    n = p[p.night]
    cm_night = (n.cm0.sum() - stores.night_enabled.sum() * nights * cost) / len(n)
    q6 = ans["Q6"].set_index("period").contribution_margin_per_order
    assert q6["night"] == round(cm_night, 2) and q6["day"] == round(p[~p.night].cm0.mean(), 2)
    per_city = stores[stores.night_enabled].groupby("city").size() * nights * cost
    cm_city = ((n.groupby("city").cm0.sum() - per_city) / n.groupby("city").size()).sort_values()
    assert ans["Q7"].city[0] == cm_city.index[0]
    assert np.allclose(ans["Q7"].cm_per_night_order, cm_city.round(2).values)


def test_q8_q12(ans, pdf):
    n = pdf["dl"][pdf["dl"].post & pdf["dl"].night]
    per = n.groupby("customer_id").size()
    assert ans["Q8"].night_repeat_rate_pct[0] == round(100 * (per >= 2).mean(), 2)
    e = pd.read_csv(RAW / "experiment_assignment.csv")
    rate = n.merge(e, on="customer_id").groupby("experiment_group").size() / e.groupby("experiment_group").size()
    q12 = ans["Q12"].set_index("experiment_group")
    assert np.allclose(q12.night_orders_per_user, rate[q12.index].round(4))
    assert q12.lift_vs_control_pct["free_delivery"] == round(100 * (rate.free_delivery / rate.control - 1), 2)


def test_ask_the_data_rules():
    from ask import safe, to_sql
    assert "is_night" in to_sql("night orders by city") and "GROUP BY 1" in to_sql("night orders by city")
    assert "NOT since_launch" in to_sql("gmv before launch")
    assert safe(to_sql("refund rate night vs day"))
    assert not safe("select 1; drop table orders")
    assert not safe("select * from read_csv('x')")


def test_dashboard_runs_headless_and_matches_answer_table(ans):
    """Boot the Streamlit app without a browser; no exceptions on any tab, the
    default KPIs equal the answer table, and the ask-the-data tab answers."""
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=120).run()
    assert not at.exception, at.exception
    kpi = {m.label: m.value for m in at.metric}
    assert kpi["Orders"] == f"{int(ans['Q3'].all_orders[0]):,}"       # default filter = since launch
    at.text_input[0].set_value("margin night vs day").run()
    assert not at.exception and not at.error
    shown = [d.value for d in at.dataframe if "margin_per_order" in getattr(d.value, "columns", [])]
    q6 = ans["Q6"].set_index("period").contribution_margin_per_order
    assert shown and np.allclose(shown[-1].set_index("period").margin_per_order[["night", "day"]],
                                 q6[["night", "day"]])
