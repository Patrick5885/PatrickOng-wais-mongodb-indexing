"""Shared helpers: connection, synthetic data generator, index strategies, workload.

WAIS = Workload-Aware Index Strategy (the proposed solution).
"""
import os
import random
import string
from datetime import datetime, timedelta, timezone

from pymongo import MongoClient, ASCENDING, DESCENDING, IndexModel

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017")
DB_NAME = os.environ.get("BENCH_DB", "shop_bench")
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)  # fixed "today" -> reproducible

STATUSES = ["delivered", "shipped", "processing", "pending", "cancelled"]
STATUS_W = [0.70, 0.12, 0.08, 0.06, 0.04]
REGIONS = ["Central", "Northern", "Southern", "East Coast", "Sabah", "Sarawak", "Johor", "Penang"]
CATEGORIES = ["electronics", "fashion", "home", "beauty", "sports", "books",
              "toys", "groceries", "automotive", "health", "garden", "office"]
PAY = ["card", "fpx", "ewallet", "cod"]
OPEN_STATUSES = ["pending", "processing"]


def client():
    return MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)


def n_customers(n_docs):
    return max(1000, n_docs // 20)  # ~20 orders per customer on average


def make_order(i, rng, n_docs, marker=None):
    n_cust = n_customers(n_docs)
    # skewed customer popularity: a few heavy buyers, a long tail
    cust = int(min(n_cust, rng.paretovariate(1.2))) if rng.random() < 0.2 else rng.randint(1, n_cust)
    n_items = rng.randint(1, 5)
    items = [{"sku": f"SKU-{rng.randint(1, 50000):05d}", "qty": rng.randint(1, 4),
              "price": round(rng.uniform(5, 400), 2)} for _ in range(n_items)]
    amount = round(min(20000.0, rng.lognormvariate(4.6, 0.9)), 2)  # median ~RM100, long tail
    doc = {
        "order_no": f"ORD-{i:09d}",
        "customer_id": cust,
        "status": rng.choices(STATUSES, STATUS_W)[0],
        "region": rng.choice(REGIONS),
        "category": rng.choice(CATEGORIES),
        "order_date": NOW - timedelta(minutes=rng.randint(0, 730 * 24 * 60)),
        "amount": amount,
        "items": items,
        "payment": {"method": rng.choice(PAY), "paid": rng.random() < 0.93},
        "shipping": {"postcode": f"{rng.randint(10000, 99999)}",
                     "city": rng.choice(REGIONS)},
        "notes": "".join(rng.choices(string.ascii_lowercase + " ", k=48)),
    }
    if marker:
        doc["bench_marker"] = marker
    return doc


def load_dataset(db, n_docs, seed=42, batch=5000):
    rng = random.Random(seed)
    db.orders.drop()
    db.orders.create_index([("order_no", ASCENDING)], unique=True, name="uq_order_no")
    buf = []
    for i in range(n_docs):
        buf.append(make_order(i, rng, n_docs))
        if len(buf) == batch:
            db.orders.insert_many(buf, ordered=False)
            buf = []
    if buf:
        db.orders.insert_many(buf, ordered=False)


# ---------------------------------------------------------------------------
# Index strategies. uq_order_no (integrity) exists in ALL strategies.
# ---------------------------------------------------------------------------
STRATEGIES = {
    "S0_NoIndex": [],
    "S1_SingleField": [
        IndexModel([("customer_id", 1)], name="sf_customer"),
        IndexModel([("status", 1)], name="sf_status"),
        IndexModel([("region", 1)], name="sf_region"),
        IndexModel([("category", 1)], name="sf_category"),
        IndexModel([("order_date", -1)], name="sf_date"),
        IndexModel([("amount", -1)], name="sf_amount"),
    ],
    "S2_NaiveCompound": [  # same fields as WAIS, but range/sort-first order, no partials
        IndexModel([("order_date", -1), ("customer_id", 1)], name="nc_date_cust"),
        IndexModel([("amount", 1), ("status", 1), ("region", 1), ("order_date", -1)], name="nc_amt_status_region_date"),
        IndexModel([("order_date", -1), ("status", 1)], name="nc_date_status"),
        IndexModel([("order_date", 1), ("category", 1)], name="nc_date_cat"),
        IndexModel([("amount", -1)], name="nc_amount"),
    ],
    "S3_WAIS": [  # proposed: ESR order + covering fields + partial indexes for hot/rare subsets
        IndexModel([("customer_id", 1), ("order_date", -1), ("amount", 1)], name="w_cust_date_amt"),
        IndexModel([("status", 1), ("region", 1), ("order_date", -1), ("amount", 1)], name="w_open_status_region_date_amt",
                   partialFilterExpression={"status": {"$in": OPEN_STATUSES}}),
        IndexModel([("category", 1), ("order_date", 1), ("region", 1), ("amount", 1)], name="w_cat_date_region_amt"),
        IndexModel([("amount", -1)], name="w_highvalue_amt",
                   partialFilterExpression={"amount": {"$gte": 1000}}),
    ],
}


# ---------------------------------------------------------------------------
# Workload: 6 query templates with frequencies (weights) from an e-commerce app.
# Each builder returns (kind, spec) given a RNG and dataset size.
# ---------------------------------------------------------------------------
def q1_customer_history(rng, n):
    c = rng.randint(1, n_customers(n))
    return ("find", {"filter": {"customer_id": c}, "sort": [("order_date", -1)], "limit": 20})


def q2_ops_queue(rng, n):
    lo = rng.choice([50, 100, 200])
    return ("find", {"filter": {"status": rng.choice(["pending", "processing"]), "region": rng.choice(REGIONS),
                                "amount": {"$gte": lo, "$lte": lo * 5}},
                     "sort": [("order_date", -1)], "limit": 50})


def q3_category_revenue(rng, n):
    days = rng.choice([7, 14, 30])
    return ("agg", [
        {"$match": {"category": rng.choice(CATEGORIES), "order_date": {"$gte": NOW - timedelta(days=days)}}},
        {"$group": {"_id": "$region", "revenue": {"$sum": "$amount"}, "orders": {"$sum": 1}}},
        {"$sort": {"revenue": -1}}])


def q4_covered_statement(rng, n):
    c = rng.randint(1, n_customers(n))
    return ("find", {"filter": {"customer_id": c, "order_date": {"$gte": NOW - timedelta(days=365)}},
                     "projection": {"_id": 0, "order_date": 1, "amount": 1}})


def q5_high_value(rng, n):
    return ("find", {"filter": {"amount": {"$gte": rng.choice([1000, 1500, 2000])}},
                     "sort": [("amount", -1)], "limit": 100})


def q6_open_orders_recent(rng, n):
    return ("find", {"filter": {"status": {"$in": OPEN_STATUSES}, "region": rng.choice(REGIONS),
                                "order_date": {"$gte": NOW - timedelta(days=rng.choice([3, 7]))}},
                     "sort": [("order_date", -1)], "limit": 100})


WORKLOAD = {  # name: (builder, weight, description)
    "Q1": (q1_customer_history, 0.35, "Customer order history (E + Sort, limit 20)"),
    "Q2": (q2_ops_queue, 0.15, "Ops queue: status+region, amount range, sort date"),
    "Q3": (q3_category_revenue, 0.10, "Category revenue by region, last N days (aggregation)"),
    "Q4": (q4_covered_statement, 0.25, "Customer 12-month statement (projection)"),
    "Q5": (q5_high_value, 0.05, "High-value orders >= RM1000 (rare range)"),
    "Q6": (q6_open_orders_recent, 0.10, "Open orders in a region, last 3-7 days"),
}


def run_query(coll, kind, spec):
    if kind == "find":
        cur = coll.find(spec["filter"], spec.get("projection"))
        if "sort" in spec:
            cur = cur.sort(spec["sort"])
        if "limit" in spec:
            cur = cur.limit(spec["limit"])
        return list(cur)
    return list(coll.aggregate(spec))


def explain_query(db, kind, spec):
    """Return executionStats summary via the explain command."""
    if kind == "find":
        cmd = {"find": "orders", "filter": spec["filter"]}
        if "projection" in spec:
            cmd["projection"] = spec["projection"]
        if "sort" in spec:
            cmd["sort"] = {k: v for k, v in spec["sort"]}
        if "limit" in spec:
            cmd["limit"] = spec["limit"]
    else:
        cmd = {"aggregate": "orders", "pipeline": spec, "cursor": {}}
    ex = db.command({"explain": cmd, "verbosity": "executionStats"})
    es = ex.get("executionStats") or _find_key(ex, "executionStats") or {}
    stages = sorted(set(_collect_stages(ex.get("queryPlanner", ex))))
    return {
        "keysExamined": es.get("totalKeysExamined", 0),
        "docsExamined": es.get("totalDocsExamined", 0),
        "nReturned": es.get("nReturned", 0),
        "execMs": es.get("executionTimeMillis", 0),
        "stages": "+".join(stages),
        "indexName": ",".join(sorted(set(_collect_key(ex.get("queryPlanner", ex), "indexName")))) or "-",
    }


def _find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = _find_key(v, key)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, key)
            if r:
                return r
    return None


def _collect_key(obj, key, out=None):
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "rejectedPlans":
                continue
            if k == key and isinstance(v, str):
                out.append(v)
            else:
                _collect_key(v, key, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_key(v, key, out)
    return out


def _collect_stages(obj):
    return [s for s in _collect_key(obj, "stage") if s.isupper()]
