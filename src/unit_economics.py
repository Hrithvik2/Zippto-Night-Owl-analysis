"""M2 - Unit economics: contribution margin build-up by hour band and city.

    python src/unit_economics.py        (run src/pipeline.py first)

Margin ladder (cost_sheet.json):
    GMV
  - discount
  = net merchandise value         x 22% = goods margin
  + delivery fee                        = NET REVENUE
  - rider cost (by IST hour)
  - packaging (INR 7)                   = CM before store cost   (variable margin)
  - night store cost (INR 2,300 per night-enabled store per night since launch)
                                        = CONTRIBUTION MARGIN

The night store cost is taken from the store_nights calendar grid, never from
the orders table, so a store-night with no orders is still charged.
"""
import json
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "clean"
OUT = ROOT / "outputs"


def con_():
    con = duckdb.connect()
    con.execute(f"CREATE VIEW o AS SELECT * FROM '{(CLEAN / 'orders_enriched.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW sn AS SELECT * FROM '{(CLEAN / 'store_nights.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW c AS SELECT * FROM '{(CLEAN / 'customers.parquet').as_posix()}'")
    con.execute(f"CREATE VIEW r AS SELECT * FROM '{(CLEAN / 'refunds_clean.parquet').as_posix()}'")
    return con


LADDER = """
    count(*)                                   AS orders,
    avg(gmv)                                   AS gmv,
    avg(discount)                              AS discount,
    avg(goods_margin)                          AS goods_margin,
    avg(delivery_fee)                          AS delivery_fee,
    avg(net_revenue)                           AS net_revenue,
    avg(rider_cost)                            AS rider_cost,
    avg(packaging_cost)                        AS packaging_cost,
    avg(cm_before_store)                       AS cm_before_store,
    sum(cm_before_store)                       AS cm_before_store_total
"""


def ladder(con, dims, where="since_launch", store_dims=None):
    """Margin ladder grouped by dims; store cost joined from store_nights
    on store_dims (subset of dims that exist in store_nights)."""
    d = ", ".join(dims)
    q = f"SELECT {d}, {LADDER} FROM o WHERE {where} GROUP BY {d}"
    df = con.execute(q).df()
    if store_dims is None:
        store_dims = [x for x in dims if x in ("city", "store_id", "week_start")]
    sd = ", ".join(store_dims)
    sq = (f"SELECT {sd + ', ' if sd else ''}sum(store_night_cost) AS store_cost_total, "
          f"count(*) AS store_nights FROM sn {'GROUP BY ' + sd if sd else ''}")
    s = con.execute(sq).df()
    night = df["is_night"] if "is_night" in df else df["hour_band"].str.startswith("1.")
    if store_dims:
        df = df.merge(s, on=store_dims, how="left")
    else:
        df["store_cost_total"] = float(s.store_cost_total.iloc[0])
        df["store_nights"] = int(s.store_nights.iloc[0])
    df.loc[~night.values, ["store_cost_total", "store_nights"]] = 0
    df["store_cost"] = df.store_cost_total / df.orders
    df["contribution_margin"] = df.cm_before_store - df.store_cost
    df["contribution_margin_total"] = df.cm_before_store_total - df.store_cost_total
    return df.sort_values(dims).reset_index(drop=True)


def scenarios(con):
    """What night margin looks like under the decisions on the table.
    All figures are for the 8 observed weeks; assumptions are explicit."""
    base = con.execute(
        """
        WITH o2 AS (
            SELECT city, experiment_group, count(*) AS n, sum(cm_before_store) AS cm
            FROM o WHERE since_launch AND is_night GROUP BY 1, 2
        ),
        u AS (SELECT city, experiment_group, count(*) AS users FROM c GROUP BY 1, 2),
        s AS (SELECT city, sum(store_night_cost) AS store_cost, count(DISTINCT store_id) AS stores,
                     count(DISTINCT night_date) AS nights FROM sn GROUP BY 1)
        SELECT city, s.store_cost, s.stores, s.nights,
               sum(n) AS orders_actual, sum(cm) AS cm_actual,
               sum(n) FILTER (WHERE experiment_group = 'control') AS orders_ctrl,
               sum(cm) FILTER (WHERE experiment_group = 'control') AS cm_ctrl,
               sum(users) AS users_all,
               sum(users) FILTER (WHERE experiment_group = 'control') AS users_ctrl
        FROM o2 JOIN u USING (city, experiment_group) JOIN s USING (city)
        GROUP BY ALL ORDER BY city
        """
    ).df()
    b = base
    b["scale"] = b.users_all / b.users_ctrl            # everyone behaves like control
    b["orders_paid"] = b.orders_ctrl * b.scale
    b["cm_paid"] = b.cm_ctrl * b.scale
    rows = []

    def add(name, assumption, orders, cm_var, store_cost, cities):
        m = b.city.isin(cities)
        o_, c_, s_ = orders[m].sum(), cm_var[m].sum(), store_cost[m].sum()
        rows.append(dict(scenario=name, assumption=assumption, night_orders=o_,
                         cm_before_store=c_, store_cost=s_, contribution_margin=c_ - s_,
                         cm_per_order=(c_ - s_) / o_, cm_per_week=(c_ - s_) / 8))

    allc = list(b.city)
    add("A. As run (half the users on free delivery)", "Observed 8 weeks.",
        b.orders_actual, b.cm_actual, b.store_cost, allc)
    add("B. End the fee waiver, keep all 16 night stores",
        "Every user behaves like the control arm (pays INR 25). Supported by the lift having decayed to ~0 by week 8.",
        b.orders_paid, b.cm_paid, b.store_cost, allc)
    add("C. B + nights only in Bengaluru and Mumbai",
        "Exit nights in Gurugram and Hyderabad; no demand transfers.",
        b.orders_paid, b.cm_paid, b.store_cost, ["Bengaluru", "Mumbai"])
    for keep in (1.0, 0.8):
        low = b.city.isin(["Gurugram", "Hyderabad"])
        orders = b.orders_paid.where(~low, b.orders_paid * keep)
        cm = b.cm_paid.where(~low, b.cm_paid * keep)
        sc = b.store_cost.where(~low, b.store_cost / 2)
        add(f"D. B + Gurugram/Hyderabad cut from 4 to 2 night stores ({int(keep * 100)}% of demand kept)",
            "Untested: assumes the remaining 2 stores can serve the city within the 15-minute promise.",
            orders, cm, sc, allc)
    sc_df = pd.DataFrame(rows)

    city = b[["city", "stores", "nights"]].copy()
    city["orders_per_store_night_actual"] = b.orders_actual / (b.stores * b.nights)
    city["cm_before_store_per_order_actual"] = b.cm_actual / b.orders_actual
    city["cm_per_order_actual"] = (b.cm_actual - b.store_cost) / b.orders_actual
    city["orders_per_store_night_paid"] = b.orders_paid / (b.stores * b.nights)
    city["cm_before_store_per_order_paid"] = b.cm_paid / b.orders_paid
    city["breakeven_orders_per_store_night_paid"] = 2300 / city.cm_before_store_per_order_paid
    city["cm_per_order_paid"] = (b.cm_paid - b.store_cost) / b.orders_paid
    city["cm_total_paid_8wk"] = b.cm_paid - b.store_cost
    return sc_df, city


def main():
    con = con_()
    pd.set_option("display.width", 250, "display.max_columns", 40, "display.float_format", "{:,.2f}".format)

    nd = ladder(con, ["is_night"], store_dims=[])
    nd.insert(0, "period", nd.is_night.map({True: "night", False: "day"}))
    band = ladder(con, ["hour_band"], store_dims=[])
    band_city = ladder(con, ["hour_band", "city"], store_dims=["city"])
    city_night = ladder(con, ["city", "is_night"], where="since_launch AND is_night", store_dims=["city"])
    store = ladder(con, ["city", "store_id", "is_night"], where="since_launch AND is_night",
                   store_dims=["store_id"])
    weekly = ladder(con, ["week_start", "is_night"], where="since_launch AND is_night",
                    store_dims=["week_start"])
    sc, city_sc = scenarios(con)

    # Did nights cannibalise the day business? Day orders per week, before vs after.
    canni = con.execute(
        """
        SELECT since_launch, count(*) / 8.0 AS day_orders_per_week,
               sum(cm_before_store) / 8.0   AS day_margin_per_week,
               count(*) FILTER (WHERE hour_ist >= 22) / 8.0 AS late_evening_orders_per_week
        FROM o WHERE NOT is_night GROUP BY 1 ORDER BY 1
        """
    ).df()

    # Sensitivities
    sens = con.execute(
        """
        SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
               count(*) AS orders,
               sum(refund_amount) / count(*)          AS refund_per_order,
               0.22 * sum(refund_amount) / count(*)   AS refund_hit_margin_only,
               sum(refund_amount) / count(*)          AS refund_hit_full_writeoff
        FROM o WHERE since_launch GROUP BY 1 ORDER BY 1 DESC
        """
    ).df()
    sens = sens.merge(nd[["period", "contribution_margin"]], on="period")
    sens["cm_refund_adj_low"] = sens.contribution_margin - sens.refund_hit_margin_only
    sens["cm_refund_adj_high"] = sens.contribution_margin - sens.refund_hit_full_writeoff

    q2_alt = con.execute(
        """
        SELECT o.city, sum(r.refund_amount) AS refunds_by_refund_date
        FROM r JOIN o USING (order_id)
        WHERE r.refunded_at_ist >= TIMESTAMP '2026-09-28'
        GROUP BY 1 ORDER BY 1
        """
    ).df()

    nd.to_csv(OUT / "ue_night_day.csv", index=False)
    band.to_csv(OUT / "ue_hour_band.csv", index=False)
    band_city.to_csv(OUT / "ue_band_city.csv", index=False)
    city_night.to_csv(OUT / "ue_city_night.csv", index=False)
    store.to_csv(OUT / "ue_store_night.csv", index=False)
    weekly.to_csv(OUT / "ue_weekly_night.csv", index=False)
    sc.to_csv(OUT / "ue_scenarios.csv", index=False)
    city_sc.to_csv(OUT / "ue_city_scenarios.csv", index=False)
    canni.to_csv(OUT / "ue_cannibalisation.csv", index=False)
    sens.to_csv(OUT / "ue_refund_sensitivity.csv", index=False)
    q2_alt.to_csv(OUT / "q2_refund_date_alternative.csv", index=False)

    night = nd[nd.period == "night"].iloc[0]
    (OUT / "ue_summary.json").write_text(json.dumps(dict(
        night_cm_per_order=float(night.contribution_margin),
        night_cm_total_8wk=float(night.contribution_margin_total),
        night_store_cost_total=float(night.store_cost_total),
        night_breakeven_orders_per_store_night=float(2300 / night.cm_before_store),
        night_orders_per_store_night=float(night.orders / night.store_nights),
    ), indent=2), encoding="utf-8")

    cols = ["orders", "gmv", "discount", "goods_margin", "delivery_fee", "net_revenue", "rider_cost",
            "packaging_cost", "cm_before_store", "store_cost", "contribution_margin", "contribution_margin_total"]
    print("== Night vs day ==\n", nd[["period"] + cols].to_string(index=False))
    print("\n== Hour band ==\n", band[["hour_band"] + cols].to_string(index=False))
    print("\n== Hour band x city ==\n", band_city[["hour_band", "city"] + cols].to_string(index=False))
    print("\n== Store ==\n", store[["city", "store_id", "orders", "cm_before_store", "store_cost",
                                    "contribution_margin"]].to_string(index=False))
    print("\n== Weekly night ==\n", weekly[["week_start", "orders", "delivery_fee", "cm_before_store",
                                            "store_cost", "contribution_margin"]].to_string(index=False))
    print("\n== Scenarios ==\n", sc.drop(columns="assumption").to_string(index=False))
    print("\n== City scenarios ==\n", city_sc.to_string(index=False))
    print("\n== Cannibalisation ==\n", canni.to_string(index=False))
    print("\n== Refund sensitivity ==\n", sens.to_string(index=False))
    print("\n== Q2 alt ==\n", q2_alt.to_string(index=False))


if __name__ == "__main__":
    main()
