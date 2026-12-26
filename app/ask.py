"""Ask the data: plain-English question -> SQL, by transparent rules.

No LLM on purpose: the translation is deterministic, the SQL is shown to the
user, and a number can never be invented. Anything the rules cannot parse
falls back to a sensible default the user can edit.
"""
import re

CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]

METRICS = [
    (r"net gmv", "round(sum(gmv) - sum(refund_amount), 2)", "net_gmv"),
    (r"refund rate|refund", "round(100.0 * sum(refund_amount) / sum(gmv), 2)", "refund_rate_pct"),
    (r"on.?time|late|sla", "round(100.0 * avg(CAST(on_time AS INT)), 2)", "on_time_pct"),
    (r"repeat", "__repeat__", "repeat_rate_pct"),
    (r"margin|profit|contribution|\bcm\b", "round(avg(contribution_margin), 2)", "margin_per_order"),
    (r"aov|average order|basket", "round(avg(gmv), 2)", "aov"),
    (r"night share|share of night|share of orders", "round(100.0 * avg(CAST(is_night AS INT)), 2)", "night_share_pct"),
    (r"customers|users", "count(DISTINCT customer_id)", "customers"),
    (r"gmv|sales|revenue", "round(sum(gmv), 2)", "gmv"),
    (r"orders|how many|count|volume", "count(*)", "orders"),
]
DIMS = [
    (r"by city|per city|each city|cities|which city", "city"),
    (r"by store|per store|each store|which store", "store_id"),
    (r"by week|per week|weekly|trend|over time", "week_no"),
    (r"by hour band|hour band|time of day", "hour_band"),
    (r"by hour(?! band)|per hour|hourly", "hour_ist"),
    (r"by group|experiment|free delivery vs|control vs|treatment", "experiment_group"),
    (r"night (vs|and|or|versus) day|day (vs|and|or|versus) night", "CASE WHEN is_night THEN 'night' ELSE 'day' END"),
    (r"by promo|promo code", "coalesce(promo_code, 'none')"),
]


def to_sql(text):
    t = text.lower()
    metric = next(((e, n) for p, e, n in METRICS if re.search(p, t)), ("count(*)", "orders"))
    dims = [d for p, d in DIMS if re.search(p, t)]
    conds = []
    cities = [c for c in CITIES if c.lower() in t] + \
             [c for a, c in {"bangalore": "Bengaluru", "blr": "Bengaluru", "bombay": "Mumbai",
                             "gurgaon": "Gurugram", "hyd ": "Hyderabad"}.items() if a in t]
    if cities:
        conds.append("city IN (" + ", ".join(f"'{c}'" for c in sorted(set(cities))) + ")")
    has_nd = any("is_night" in d for d in dims)
    if not has_nd and metric[1] != "night_share_pct":
        if re.search(r"\bnight", t):
            conds.append("is_night")
        elif re.search(r"\bday(time)?\b", t) and "per day" not in t:
            conds.append("NOT is_night")
    if "experiment_group" not in dims:
        if re.search(r"free.?delivery", t):
            conds.append("experiment_group = 'free_delivery'")
        elif "control" in t:
            conds.append("experiment_group = 'control'")
    mw = re.search(r"week (\d{1,2})", t)
    if mw:
        conds.append(f"week_no = {int(mw.group(1))}")
    elif re.search(r"before launch|pre.?launch", t):
        conds.append("NOT since_launch")
    elif not re.search(r"all (16 )?weeks|overall|all time|entire", t):
        conds.append("since_launch")
    where_ = " AND ".join(conds) or "TRUE"
    sel = ", ".join(f"{d} AS {re.sub(r'[^a-z_]', '', d.split(' ')[0].lower()) or 'period'}"
                    if "CASE" in d or "coalesce" in d else d for d in dims)
    sel = sel.replace("CASE WHEN is_night THEN 'night' ELSE 'day' END AS case",
                      "CASE WHEN is_night THEN 'night' ELSE 'day' END AS period") \
             .replace("coalesce(promo_code, 'none') AS coalescepromo_code", "coalesce(promo_code, 'none') AS promo")
    n = len(dims)
    grp = f"\nGROUP BY {', '.join(str(i + 1) for i in range(n))}" if n else ""
    if metric[0] == "__repeat__":
        inner = (f"SELECT {sel + ', ' if sel else ''}customer_id, count(*) AS n\n    FROM orders\n    WHERE {where_}\n"
                 f"    GROUP BY {', '.join(str(i + 1) for i in range(n + 1))}")
        return (f"SELECT {''.join(str(i + 1) + ', ' for i in range(0)) }"
                f"{', '.join(c.split(' AS ')[-1] for c in sel.split(', ')) + ', ' if sel else ''}"
                f"count(*) AS customers,\n       round(100.0 * count(*) FILTER (WHERE n >= 2) / count(*), 2) AS repeat_rate_pct\n"
                f"FROM (\n    {inner}\n){grp}\nORDER BY {'1' if n else 'repeat_rate_pct'}")
    order = "\nORDER BY 1" if n else ""
    if re.search(r"which|highest|lowest|most|worst|best|top|rank", t) and n:
        asc = re.search(r"lowest|worst|most negative|least", t)
        order = f"\nORDER BY {metric[1]} {'ASC' if asc else 'DESC'}"
    extra = ", count(*) AS orders" if metric[1] != "orders" else ""
    return f"SELECT {sel + ', ' if sel else ''}{metric[0]} AS {metric[1]}{extra}\nFROM orders\nWHERE {where_}{grp}{order}"


def safe(sql):
    s = sql.strip().rstrip(";")
    return (re.match(r"(?is)^\s*(select|with)\b", s) and ";" not in s and not re.search(
        r"(?i)\b(insert|update|delete|drop|create|alter|attach|copy|install|load|pragma|export|read_\w+|glob)\b", s))
