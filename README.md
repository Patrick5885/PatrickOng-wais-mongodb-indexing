# WAIS: Workload-Aware Index Strategy for MongoDB

***MAY CHECK EVIDENCE FILES FOR SCREENSHOT AS EVIDENCE DURING THE EXPERIMENT***











Code, data generator and results for the SEG2102 report *"Workload-Aware Compound and Partial
Indexing in MongoDB: Balancing Retrieval Latency, Storage Overhead and Write Cost in a Document Database"*.

## What it does
Compares four index strategies on a synthetic e-commerce `orders` collection (100K / 500K / 1M documents):

| ID | Strategy | Indexes |
|----|----------|---------|
| S0 | No secondary index (baseline) | `_id`, unique `order_no` only |
| S1 | Single-field "index everything" | 6 single-field indexes |
| S2 | Naive compound (range/sort first) | 5 compound/single indexes, same fields as WAIS |
| S3 | **WAIS (proposed)** | 4 indexes: ESR-ordered, covering, 2 partial |

Workload: 6 query templates (Q1–Q6) weighted by frequency (see `common.py`).
Metrics: mean/p50/p95 latency, keys & docs examined (explain), index size, build time,
insert & update throughput, plus integrity ($jsonSchema, unique index) and RBAC tests.

## Run it
```bash
docker compose up -d                  # MongoDB 8.0 on :27017 and an --auth instance on :27018
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_benchmark.py --sizes 100000 500000 1000000 --runs 30   # ~15-30 min
python integrity_demo.py
python rbac_demo.py
python make_figures.py
```
Outputs land in `results/` (CSV/JSON + log) and `figures/` (300-dpi PNGs).
Set `MONGO_URI` / `AUTH_URI` to point at another server (e.g. MongoDB Atlas free tier).

## Files
- `common.py` – data generator (seeded), index strategies, workload, explain helper
- `run_benchmark.py` – main experiment
- `integrity_demo.py` – schema validation, unique index, partial-index semantics, validator overhead
- `rbac_demo.py` – least-privilege roles (app_service, analyst, dba_index)
- `make_figures.py` – figures used in the report
- `docker-compose.yml`, `requirements.txt`

## Notes
- `report_numbers.py` prints every figure the report quotes, computed from your `results/`.
- The passwords in `docker-compose.yml` and `rbac_demo.py` are demo values for a local test server only.
- Results shipped in `results/` came from MongoDB 8.0.40 on a 2-vCPU Linux host; your run will overwrite them.
