import argparse
from contextlib import closing
from pathlib import Path

from app.db import PRODUCT, WAREHOUSE, connect, ensure_browser_requests

DEMO_USERS = {
    "sales1": ("Demo Sales", "SALES", "demo-sales-token"),
    "warehouse1": ("Demo Warehouse", "WAREHOUSE", "demo-warehouse-token"),
}


def reset(path=None, *, concurrency=False, scenario=False):
    if concurrency:
        on_hand, reserved = 25, 0
        orders = [("O-201", 10, 0), ("O-202", 10, 0)]
    else:
        on_hand, reserved = 100, 30
        orders = [("O-100", 30, 30)]
        if scenario:
            orders.extend([("O-101", 50, 0), ("O-102", 25, 0)])

    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with closing(connect(path)) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        with conn:
            conn.executescript("BEGIN IMMEDIATE;\n" + schema)
            ensure_browser_requests(conn)
            conn.executemany(
                "INSERT INTO users VALUES (?, ?, ?, ?)",
                [(user_id, *values) for user_id, values in DEMO_USERS.items()],
            )
            conn.execute(
                "INSERT INTO stock VALUES (?, ?, ?, ?, ?)",
                (PRODUCT, WAREHOUSE, on_hand, 10, reserved),
            )
            conn.executemany(
                "INSERT INTO orders VALUES (?, ?, ?, ?, 0, 0)",
                [(order_id, PRODUCT, ordered, active) for order_id, ordered, active in orders],
            )


def main():
    parser = argparse.ArgumentParser(description="Reset the local stock database.")
    parser.add_argument("--reset", action="store_true", required=True)
    dataset = parser.add_mutually_exclusive_group()
    dataset.add_argument("--concurrency", action="store_true")
    dataset.add_argument("--scenario", action="store_true")
    args = parser.parse_args()
    reset(concurrency=args.concurrency, scenario=args.scenario)


if __name__ == "__main__":
    main()
