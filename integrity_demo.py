"""Data-integrity experiment: unique index, $jsonSchema validation, partial-index semantics,
and the write-throughput cost of schema validation.

Usage: python integrity_demo.py      -> results/integrity_results.json
"""
import json
import os
import random
import time

from pymongo.errors import DuplicateKeyError, WriteError

from common import client, make_order

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")

ORDER_SCHEMA = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["order_no", "customer_id", "status", "order_date", "amount"],
        "properties": {
            "order_no": {"bsonType": "string", "pattern": "^ORD-[0-9]{9}$"},
            "customer_id": {"bsonType": "int", "minimum": 1},
            "status": {"enum": ["delivered", "shipped", "processing", "pending", "cancelled"]},
            "order_date": {"bsonType": "date"},
            "amount": {"bsonType": ["double", "int"], "minimum": 0},
            "items": {"bsonType": "array", "minItems": 1},
        },
    }
}


def timed_insert(coll, docs):
    t0 = time.perf_counter()
    for i in range(0, len(docs), 1000):
        coll.insert_many(docs[i:i + 1000], ordered=False)
    return len(docs) / (time.perf_counter() - t0)


def main():
    os.makedirs(OUT, exist_ok=True)
    db = client()["shop_integrity"]
    db.orders_plain.drop(); db.orders_valid.drop()
    db.create_collection("orders_plain")
    db.create_collection("orders_valid", validator=ORDER_SCHEMA, validationLevel="strict",
                         validationAction="error")
    for c in (db.orders_plain, db.orders_valid):
        c.create_index("order_no", unique=True)

    res = {}
    # 1) validation overhead (3 repetitions, 50,000 docs each)
    plain, valid = [], []
    for rep in range(3):
        rng = random.Random(rep)
        docs = [make_order(i, rng, 50000) for i in range(50000)]
        db.orders_plain.delete_many({}); db.orders_valid.delete_many({})
        plain.append(timed_insert(db.orders_plain, [dict(d) for d in docs]))
        valid.append(timed_insert(db.orders_valid, [dict(d) for d in docs]))
    res["insert_docs_per_s_no_validator"] = round(sum(plain) / 3, 1)
    res["insert_docs_per_s_with_validator"] = round(sum(valid) / 3, 1)
    res["validator_overhead_pct"] = round(100 * (1 - res["insert_docs_per_s_with_validator"] /
                                                 res["insert_docs_per_s_no_validator"]), 2)

    # 2) invalid documents are rejected
    bad_cases = {
        "negative_amount": {"amount": -5.0},
        "unknown_status": {"status": "lost"},
        "missing_customer": {"customer_id": None},
        "bad_order_no_format": {"order_no": "X-1"},
    }
    rejected = {}
    for name, patch in bad_cases.items():
        d = make_order(999999990 + len(rejected), random.Random(1), 50000)
        d.update(patch)
        if patch.get("customer_id", 0) is None:
            d.pop("customer_id")
        try:
            db.orders_valid.insert_one(d)
            rejected[name] = "ACCEPTED (unexpected)"
        except WriteError as e:
            rejected[name] = f"REJECTED code={e.code} ({e.details.get('errmsg', '')[:40]})"
    res["schema_validation_cases"] = rejected

    # 3) unique index prevents duplicate order numbers
    dup = db.orders_valid.find_one({}, {"_id": 0})
    try:
        db.orders_valid.insert_one(dup)
        res["duplicate_order_no"] = "ACCEPTED (unexpected)"
    except DuplicateKeyError as e:
        res["duplicate_order_no"] = f"REJECTED code={e.code} (E11000 duplicate key)"

    # 4) partial index correctness: a query outside the filter must NOT use the partial index
    db.orders_plain.create_index([("status", 1), ("order_date", -1)], name="p_open",
                                 partialFilterExpression={"status": {"$in": ["pending", "processing"]}})
    def plan(q):
        ex = db.command({"explain": {"find": "orders_plain", "filter": q}, "verbosity": "queryPlanner"})
        return json.dumps(ex["queryPlanner"]["winningPlan"])
    res["partial_index_used_for_pending"] = "p_open" in plan({"status": "pending"})
    res["partial_index_used_for_delivered"] = "p_open" in plan({"status": "delivered"})
    n_open = db.orders_plain.count_documents({"status": {"$in": ["pending", "processing"]}})
    res["partial_index_covers_pct_of_docs"] = round(100 * n_open / db.orders_plain.estimated_document_count(), 2)

    json.dump(res, open(os.path.join(OUT, "integrity_results.json"), "w"), indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
