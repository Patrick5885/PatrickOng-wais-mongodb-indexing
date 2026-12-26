import csv
import re
from pathlib import Path

from common import WORKLOAD, STRATEGIES

RESULTS = Path("results")
LOG = RESULTS / "benchmark_log.txt"

STRATEGY_ORDER = [
    "S0_NoIndex",
    "S1_SingleField",
    "S2_NaiveCompound",
    "S3_WAIS",
]

WEIGHTS = {name: details[1] for name, details in WORKLOAD.items()}

if abs(sum(WEIGHTS.values()) - 1.0) > 1e-9:
    raise ValueError(f"Workload weights do not sum to 1.0: {WEIGHTS}")

text = LOG.read_text(encoding="utf-16")
lines = text.splitlines()

query_rows = []
explain_rows = []
strategy_data = {}

current_size = None
current_strategy = None

strategy_pattern = re.compile(
    r"^\[(?P<size>[\d,]+)\]\s+(?P<strategy>S\d_\w+): "
    r"build\s+(?P<build>[\d.]+)s,\s+indexes\s+(?P<index_mb>[\d.]+)\s+MB"
)

query_pattern = re.compile(
    r"^\s*(?P<query>Q[1-6]):\s+mean\s+(?P<mean>[\d.]+)\s+ms\s+"
    r"p95\s+(?P<p95>[\d.]+)\s+ms\s+"
    r"keys\s+(?P<keys>\d+)\s+docs\s+(?P<docs>\d+)\s+"
    r"ret\s+(?P<returned>\d+)\s+"
    r"(?P<stages>[A-Z_+]+)\s+\[(?P<index>[^\]]+)\]"
)

writes_pattern = re.compile(
    r"^\s*writes:\s+insert\s+(?P<insert>[\d,]+)\s+docs/s,\s+"
    r"update\s+(?P<update>[\d,]+)\s+ops/s"
)

for line in lines:
    strategy_match = strategy_pattern.search(line)

    if strategy_match:
        current_size = int(strategy_match.group("size").replace(",", ""))
        current_strategy = strategy_match.group("strategy")

        strategy_data[(current_size, current_strategy)] = {
            "build_s": float(strategy_match.group("build")),
            "total_index_mb": float(strategy_match.group("index_mb")),
            "insert_docs_per_s": "",
            "update_ops_per_s": "",
            "queries": {},
        }
        continue

    if current_size is None or current_strategy is None:
        continue

    query_match = query_pattern.search(line)

    if query_match:
        q = query_match.group("query")
        mean = float(query_match.group("mean"))
        p95 = float(query_match.group("p95"))
        keys = int(query_match.group("keys"))
        docs = int(query_match.group("docs"))
        returned = int(query_match.group("returned"))
        stages = query_match.group("stages")
        index_name = query_match.group("index")

        query_rows.append({
            "size": current_size,
            "strategy": current_strategy,
            "query": q,
            "weight": WEIGHTS[q],
            "mean_ms": mean,
            "p50_ms": "",
            "p95_ms": p95,
            "min_ms": "",
            "max_ms": "",
        })

        explain_rows.append({
            "size": current_size,
            "strategy": current_strategy,
            "query": q,
            "keysExamined": keys,
            "docsExamined": docs,
            "nReturned": returned,
            "execMs": "",
            "stages": stages,
            "indexName": "" if index_name == "-" else index_name,
        })

        strategy_data[(current_size, current_strategy)]["queries"][q] = {
            "mean": mean,
            "p95": p95,
        }
        continue

    writes_match = writes_pattern.search(line)

    if writes_match:
        strategy_data[(current_size, current_strategy)]["insert_docs_per_s"] = (
            int(writes_match.group("insert").replace(",", ""))
        )
        strategy_data[(current_size, current_strategy)]["update_ops_per_s"] = (
            int(writes_match.group("update").replace(",", ""))
        )

expected_sizes = [100000, 500000, 1000000]
expected_queries = len(WEIGHTS)

if len(query_rows) != 72:
    raise ValueError(
        f"Expected 72 query rows, found {len(query_rows)}. "
        "No CSV files have been written."
    )

if len(explain_rows) != 72:
    raise ValueError(
        f"Expected 72 explain rows, found {len(explain_rows)}. "
        "No CSV files have been written."
    )

expected_strategy_rows = len(expected_sizes) * len(STRATEGY_ORDER)

if len(strategy_data) != expected_strategy_rows:
    raise ValueError(
        f"Expected {expected_strategy_rows} strategy records, "
        f"found {len(strategy_data)}. No CSV files have been written."
    )

strategy_rows = []

for size in expected_sizes:
    for strategy in STRATEGY_ORDER:
        item = strategy_data[(size, strategy)]
        queries = item["queries"]

        if len(queries) != expected_queries:
            raise ValueError(
                f"{size} {strategy}: expected {expected_queries} queries, "
                f"found {len(queries)}."
            )

        weighted_mean = sum(
            WEIGHTS[q] * queries[q]["mean"] for q in WEIGHTS
        )
        weighted_p95 = sum(
            WEIGHTS[q] * queries[q]["p95"] for q in WEIGHTS
        )

        strategy_rows.append({
            "size": size,
            "strategy": strategy,
            "n_indexes": len(STRATEGIES[strategy]),
            "build_s": item["build_s"],
            "total_index_mb": item["total_index_mb"],
            "secondary_index_mb": "",
            "data_mb": "",
            "weighted_mean_ms": round(weighted_mean, 3),
            "weighted_p95_ms": round(weighted_p95, 3),
            "insert_docs_per_s": item["insert_docs_per_s"],
            "update_ops_per_s": item["update_ops_per_s"],
            "index_sizes_json": "",
        })

def write_csv(filename, rows, columns):
    path = RESULTS / filename
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Rebuilt {path}: {len(rows)} rows")

write_csv(
    "query_results.csv",
    query_rows,
    [
        "size", "strategy", "query", "weight", "mean_ms",
        "p50_ms", "p95_ms", "min_ms", "max_ms",
    ],
)

write_csv(
    "explain_results.csv",
    explain_rows,
    [
        "size", "strategy", "query", "keysExamined",
        "docsExamined", "nReturned", "execMs", "stages", "indexName",
    ],
)

write_csv(
    "strategy_results.csv",
    strategy_rows,
    [
        "size", "strategy", "n_indexes", "build_s",
        "total_index_mb", "secondary_index_mb", "data_mb",
        "weighted_mean_ms", "weighted_p95_ms",
        "insert_docs_per_s", "update_ops_per_s", "index_sizes_json",
    ],
)

print("\nRecovery validation:")
print(f"Query rows: {len(query_rows)} (expected 72)")
print(f"Explain rows: {len(explain_rows)} (expected 72)")
print(f"Strategy rows: {len(strategy_rows)} (expected 12)")
print(f"Dataset sizes: {expected_sizes}")
print("Workload weights:", WEIGHTS)
print("\nRecovery completed. Original benchmark log and write results were not changed.")

