"""Access-control experiment (MongoDB RBAC). Needs a mongod started with --auth
(docker compose service `mongo-auth` on port 27018, root user admin/ChangeMe_Admin123).

Usage: python rbac_demo.py      -> results/rbac_results.json
Env:   AUTH_URI (default mongodb://admin:ChangeMe_Admin123@127.0.0.1:27018/?authSource=admin)
"""
import json
import os

from pymongo import MongoClient
from pymongo.errors import OperationFailure

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
ADMIN_URI = os.environ.get("AUTH_URI", "mongodb://admin:ChangeMe_Admin123@127.0.0.1:27018/?authSource=admin")
HOST = ADMIN_URI.split("@")[1].split("/")[0]

USERS = {  # least-privilege principals for the orders service
    "app_service": ("App_Pass_2026!", [{"role": "readWrite", "db": "shop"}]),
    "analyst": ("Analyst_Pass_2026!", [{"role": "ordersReader", "db": "shop"}]),
    "dba_index": ("Dba_Pass_2026!", [{"role": "indexManager", "db": "shop"}]),
}


def try_op(fn):
    try:
        fn()
        return "ALLOWED"
    except OperationFailure as e:
        return f"DENIED (code {e.code}: {(e.details or {}).get("codeName", "")})"


def main():
    os.makedirs(OUT, exist_ok=True)
    admin = MongoClient(ADMIN_URI)
    shop = admin["shop"]
    shop.orders.drop()
    shop.orders.insert_one({"order_no": "ORD-000000001", "customer_id": 1, "status": "pending", "amount": 10.0})
    for r in ("ordersReader", "indexManager"):
        try:
            shop.command("dropRole", r)
        except OperationFailure:
            pass
    # analyst: read-only on ONE collection (no other collections, no writes)
    shop.command("createRole", "ordersReader",
                 privileges=[{"resource": {"db": "shop", "collection": "orders"}, "actions": ["find"]}], roles=[])
    # DBA for indexing only: can create/drop indexes and read stats, cannot read or change data
    shop.command("createRole", "indexManager",
                 privileges=[{"resource": {"db": "shop", "collection": "orders"},
                              "actions": ["createIndex", "dropIndex", "listIndexes", "collStats", "indexStats"]}],
                 roles=[])
    for u, (pw, roles) in USERS.items():
        try:
            shop.command("dropUser", u)
        except OperationFailure:
            pass
        shop.command("createUser", u, pwd=pw, roles=roles)

    def conn(u):
        return MongoClient(f"mongodb://{u}:{USERS[u][0]}@{HOST}/?authSource=shop")["shop"]

    matrix = {}
    for u in USERS:
        db = conn(u)
        matrix[u] = {
            "find orders": try_op(lambda: db.orders.find_one()),
            "insert order": try_op(lambda: db.orders.insert_one({"order_no": f"ORD-9{u}", "status": "pending"})),
            "create index": try_op(lambda: db.orders.create_index(f"field_{u}", name=f"ix_{u}")),
            "drop a collection": try_op(lambda: db.tmp_probe.drop()),
            "read other collection": try_op(lambda: db.customers.find_one()),
        }
    json.dump(matrix, open(os.path.join(OUT, "rbac_results.json"), "w"), indent=2)
    print(json.dumps(matrix, indent=2))


if __name__ == "__main__":
    main()
