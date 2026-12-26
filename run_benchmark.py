"""Main experiment: compares 4 index strategies on a MongoDB orders collection.

Usage:  python run_benchmark.py --sizes 100000 500000 1000000 --runs 30
Outputs: results/query_results.csv, results/explain_results.csv,
         results/strategy_results.csv, results/environment.json
"""
import argparse
import csv
import json
import os
import platform
import random
import statistics
import time

from common import (client, DB_NAME, STRATEGIES, WORKLOAD, load_dataset, make_order,
                    run_query, explain_query)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def pct(values, p):
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round(p / 100.0 * (len(s) - 1)))))
    return s[k]


def reset_indexes(coll):
    for ix in coll.list_indexes():
        if ix["name"] not in ("_id_", "uq_order_no"):
            coll.drop_index(ix["name"])


def index_sizes(db):
    st = next(db.orders.aggregate([{"$collStats": {"storageStats": {}}}]))["storageStats"]
    return st["totalIndexSize"], st["indexSizes"], st["size"], st["storageSize"]


def write_test(db, n_docs, strategy, n_insert=20000, n_update=5000):
    """Insert new orders and update them with the strategy's indexes in place."""
    coll = db.orders
    rng = random.Random(7)
    docs = [make_order(10**8 + i, rng, n_docs, marker="w") for i in range(n_insert)]
    t0 = time.perf_counter()
    for i in range(0, n_insert, 1000):
        coll.insert_many(docs[i:i + 1000], ordered=False)
    ins_s = time.perf_counter() - t0
    targets = [d["order_no"] for d in docs[:n_update]]
    t0 = time.perf_counter()
    for no in targets:  # status transition, like an order moving through fulfilment
        coll.update_one({"order_no": no}, {"$set": {"status": rng.choice(["pending", "processing", "shipped", "delivered"]),
                                                     "amount": round(rng.uniform(10, 5000), 2)}})
    upd_s = time.perf_counter() - t0
    coll.delete_many({"bench_marker": "w"})
    return n_insert / ins_s, n_update / upd_s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", nargs="+", type=int, default=[100000, 500000, 1000000])
    ap.add_argument("--runs", type=int, default=30)
    ap.add_argument("--warmup", type=int, default=5)
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    cl = client()
    db = cl[DB_NAME]
    info = cl.server_info()
    env = {"mongodb_version": info["version"], "python": platform.python_version(),
           "os": platform.platform(), "cpu_count": os.cpu_count(), "sizes": args.sizes,
           "runs_per_query": args.runs, "warmup": args.warmup}
    json.dump(env, open(os.path.join(OUT, "environment.json"), "w"), indent=2)
    print("Environment:", env)

    qf = open(os.path.join(OUT, "query_results.csv"), "w", newline="")
    ef = open(os.path.join(OUT, "explain_results.csv"), "w", newline="")
    sf = open(os.path.join(OUT, "strategy_results.csv"), "w", newline="")
    qw = csv.writer(qf); ew = csv.writer(ef); sw = csv.writer(sf)
    qw.writerow(["size", "strategy", "query", "weight", "mean_ms", "p50_ms", "p95_ms", "min_ms", "max_ms"])
    ew.writerow(["size", "strategy", "query", "keysExamined", "docsExamined", "nReturned", "execMs", "stages", "indexName"])
    sw.writerow(["size", "strategy", "n_indexes", "build_s", "total_index_mb", "secondary_index_mb",
                 "data_mb", "weighted_mean_ms", "weighted_p95_ms", "insert_docs_per_s", "update_ops_per_s", "index_sizes_json"])

    for n in args.sizes:
        print(f"\n=== Loading {n:,} documents ===")
        t0 = time.perf_counter()
        load_dataset(db, n)
        print(f"loaded in {time.perf_counter() - t0:.1f}s")
        base_total, base_sizes, data_b, _ = index_sizes(db)
        base_mb = base_total / 2**20

        for sname, models in STRATEGIES.items():
            coll = db.orders
            reset_indexes(coll)
            t0 = time.perf_counter()
            if models:
                coll.create_indexes(models)
            build_s = time.perf_counter() - t0
            total, sizes, data_b, _ = index_sizes(db)
            print(f"[{n:,}] {sname}: build {build_s:.2f}s, indexes {total / 2**20:.1f} MB")

            wmean = wp95 = 0.0
            for qname, (builder, weight, _) in WORKLOAD.items():
                rng = random.Random(1000 + hash(qname) % 1000)
                for _ in range(args.warmup):
                    k, s = builder(rng, n); run_query(coll, k, s)
                lat = []
                rng = random.Random(2000 + int(qname[1]))  # identical params across strategies
                params = [builder(rng, n) for _ in range(args.runs)]
                for k, s in params:
                    t = time.perf_counter(); run_query(coll, k, s); lat.append((time.perf_counter() - t) * 1000)
                mean, p50, p95 = statistics.mean(lat), pct(lat, 50), pct(lat, 95)
                wmean += weight * mean; wp95 += weight * p95
                qw.writerow([n, sname, qname, weight, f"{mean:.3f}", f"{p50:.3f}", f"{p95:.3f}",
                             f"{min(lat):.3f}", f"{max(lat):.3f}"])
                k, s = params[0]
                ex = explain_query(db, k, s)
                ew.writerow([n, sname, qname, ex["keysExamined"], ex["docsExamined"], ex["nReturned"],
                             ex["execMs"], ex["stages"], ex["indexName"]])
                print(f"   {qname}: mean {mean:8.2f} ms  p95 {p95:8.2f} ms  keys {ex['keysExamined']:>8} "
                      f"docs {ex['docsExamined']:>8} ret {ex['nReturned']:>5}  {ex['stages']} [{ex['indexName']}]")
            ins, upd = write_test(db, n, sname)
            print(f"   writes: insert {ins:,.0f} docs/s, update {upd:,.0f} ops/s")
            sw.writerow([n, sname, len(models), f"{build_s:.3f}", f"{total / 2**20:.3f}",
                         f"{(total - base_total) / 2**20:.3f}", f"{data_b / 2**20:.2f}",
                         f"{wmean:.3f}", f"{wp95:.3f}", f"{ins:.1f}", f"{upd:.1f}",
                         json.dumps({k: round(v / 2**20, 3) for k, v in sizes.items()})])
            qf.flush(); ef.flush(); sf.flush()
    print("\nDone. Results in", OUT)


if __name__ == "__main__":
    main()
