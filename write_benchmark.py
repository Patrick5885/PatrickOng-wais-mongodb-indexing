"""Repeated write-cost test (index maintenance overhead). Run after run_benchmark.py,
which leaves the largest dataset loaded.

Usage: python write_benchmark.py --reps 5   -> results/write_results.csv
"""
import argparse
import csv
import os
import statistics

from common import client, DB_NAME, STRATEGIES
from run_benchmark import reset_indexes, write_test, OUT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=5)
    args = ap.parse_args()
    db = client()[DB_NAME]
    n = db.orders.estimated_document_count()
    rows = []
    for sname, models in STRATEGIES.items():
        reset_indexes(db.orders)
        if models:
            db.orders.create_indexes(models)
        write_test(db, n, sname, n_insert=5000, n_update=500)  # warm-up
        ins, upd = [], []
        for _ in range(args.reps):
            i, u = write_test(db, n, sname)
            ins.append(i); upd.append(u)
        rows.append([n, sname, len(models) + 2, f"{statistics.mean(ins):.1f}", f"{statistics.stdev(ins):.1f}",
                     f"{statistics.mean(upd):.1f}", f"{statistics.stdev(upd):.1f}"])
        print(rows[-1])
    with open(os.path.join(OUT, "write_results.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["size", "strategy", "total_indexes", "insert_mean", "insert_sd", "update_mean", "update_sd"])
        w.writerows(rows)


if __name__ == "__main__":
    main()
