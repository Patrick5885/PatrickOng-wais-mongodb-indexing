"""Prints every number used in the report, computed from YOUR results/ files,
grouped by the report table/section where it appears.
Usage: python report_numbers.py > results/report_numbers.txt
"""
import csv
import json
import os

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
Q = list(csv.DictReader(open(os.path.join(R, "query_results.csv"))))
E = list(csv.DictReader(open(os.path.join(R, "explain_results.csv"))))
S = list(csv.DictReader(open(os.path.join(R, "strategy_results.csv"))))
W = {r["strategy"]: r for r in csv.DictReader(open(os.path.join(R, "write_results.csv")))}
I = json.load(open(os.path.join(R, "integrity_results.json")))
ST = ["S0_NoIndex", "S1_SingleField", "S2_NaiveCompound", "S3_WAIS"]
sizes = sorted({int(r["size"]) for r in S}); N = str(max(sizes))
f = lambda x: float(x)


def q(s, qq, k, n=N):
    return f(next(r[k] for r in Q if r["size"] == n and r["strategy"] == s and r["query"] == qq))


def st(s, k, n=N):
    return f(next(r for r in S if r["size"] == n and r["strategy"] == s)[k])


print(f"=== TABLE IV: mean / p95 latency (ms) at {int(N):,} docs ===")
for qq in ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6"]:
    print(qq, " | ".join(f"{s}: {q(s, qq, 'mean_ms'):.2f} / {q(s, qq, 'p95_ms'):.2f}" for s in ST))
print("Weighted", " | ".join(f"{s}: {st(s, 'weighted_mean_ms'):.2f} / {st(s, 'weighted_p95_ms'):.2f}" for s in ST))
w = {s: st(s, "weighted_mean_ms") for s in ST}; p = {s: st(s, "weighted_p95_ms") for s in ST}
print(f"\nWAIS vs S1: mean {w['S1_SingleField']/w['S3_WAIS']:.1f}x, p95 {p['S1_SingleField']/p['S3_WAIS']:.1f}x;"
      f" vs S0 {w['S0_NoIndex']/w['S3_WAIS']:.0f}x; vs S2 {w['S2_NaiveCompound']/w['S3_WAIS']:.0f}x")
print(f"Q2 p95 S1/WAIS {q('S1_SingleField','Q2','p95_ms')/q('S3_WAIS','Q2','p95_ms'):.0f}x; "
      f"Q3 mean S1/WAIS {q('S1_SingleField','Q3','mean_ms')/q('S3_WAIS','Q3','mean_ms'):.1f}x")

print(f"\n=== TABLE V: explain (keys / docs / returned; index) at {int(N):,} ===")
for r in E:
    if r["size"] == N and r["strategy"] != "S0_NoIndex":
        print(r["strategy"], r["query"], f"{int(r['keysExamined']):,} / {int(r['docsExamined']):,} / {r['nReturned']}",
              r["indexName"], r["stages"])

print("\n=== Scalability (weighted mean ms per size; growth smallest->largest) ===")
for s in ST:
    vals = [st(s, "weighted_mean_ms", str(n)) for n in sizes]
    print(s, " -> ".join(f"{v:.2f}" for v in vals), f"growth {vals[-1]/vals[0]:.1f}x")


write_size = int(W[ST[0]]["size"])

# The original benchmark log records total index size.
# Additional secondary index size is calculated against
# the no-index baseline at the same dataset size.
sm = {
    s: st(s, "total_index_mb") - st("S0_NoIndex", "total_index_mb")
    for s in ST
}

print(
    f"\n=== TABLE VI: index cost at {int(N):,} docs "
    f"(write throughput measured separately at {write_size:,} docs) ==="
)

for s in ST:
    print(
        s,
        f"indexes {st(s, 'n_indexes'):.0f}, "
        f"additional index MB {sm[s]:.1f}, "
        f"total index MB {st(s, 'total_index_mb'):.1f}, "
        f"build s {st(s, 'build_s'):.2f}, "
        f"inserts {f(W[s]['insert_mean'])/1000:.1f} "
        f"+- {f(W[s]['insert_sd'])/1000:.1f} k/s, "
        f"updates {f(W[s]['update_mean']):,.0f}/s"
    )

print("Index storage comparisons (additional index MB):")
print(
    f"WAIS vs S2: "
    f"{100*(1-sm['S3_WAIS']/sm['S2_NaiveCompound']):.1f}% less"
)
print(
    f"WAIS vs S1: "
    f"{100*(sm['S3_WAIS']/sm['S1_SingleField']-1):.1f}% more"
)

print(
    f"WAIS inserts vs S0: "
    f"{100*(1-f(W['S3_WAIS']['insert_mean'])/f(W['S0_NoIndex']['insert_mean'])):.1f}% lower; "
    f"vs S2: "
    f"{f(W['S3_WAIS']['insert_mean'])/f(W['S2_NaiveCompound']['insert_mean']):.1f}x"
)

b = {s: st(s, "build_s") for s in ST}

print(
    f"WAIS build faster than S1 by "
    f"{100*(1-b['S3_WAIS']/b['S1_SingleField']):.0f}%, "
    f"than S2 by "
    f"{100*(1-b['S3_WAIS']/b['S2_NaiveCompound']):.0f}%"
)

print(
    "Note: individual index sizes and collection data size "
    "were not recorded in the recovered benchmark log."
)

print("\n=== TABLE VII: integrity ===")
print(json.dumps(I, indent=1))
if os.path.exists(os.path.join(R, "rbac_results.json")):
    print(json.dumps(json.load(open(os.path.join(R, "rbac_results.json"))), indent=1))
print("\nenvironment:", json.load(open(os.path.join(R, "environment.json"))))
