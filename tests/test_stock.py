import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.db import transaction
from app.scenario import run_scenario
from app.seed import DEMO_USERS, reset
from app.service import ServiceError, StockService

SALES = DEMO_USERS["sales1"][2]
WAREHOUSE = DEMO_USERS["warehouse1"][2]
TABLES = (("stock", "product_id"), ("orders", "order_id"), ("requests", "request_id"),
          ("audit_log", "id"), ("browser_requests", "client_key"))


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "stock.db"
    reset(path, scenario=True)
    check_invariants(path)
    return path


def check_invariants(path):
    service = StockService(path)
    stock = service.get_stock(SALES)
    orders = service.list_orders(SALES)
    assert stock["available"] == stock["on_hand"] - stock["quality_held"] - stock["reserved"]
    assert 0 <= stock["quality_held"] + stock["reserved"] <= stock["on_hand"]
    assert stock["quality_held"] >= 0 and stock["reserved"] >= 0
    assert sum(order["active_reserved"] for order in orders) == stock["reserved"]
    for order in orders:
        parts = [order[key] for key in ("active_reserved", "dispatched", "cancelled", "open_unreserved")]
        assert min(parts) >= 0 and sum(parts) == order["ordered_qty"]


def snapshot(path):
    with transaction(path) as conn:
        return {
            table: [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY {key}")]
            for table, key in TABLES
        }


def assert_rejected(path, code, operation):
    before = snapshot(path)
    with pytest.raises(ServiceError) as rejected:
        operation()
    assert rejected.value.code == code
    assert snapshot(path) == before
    check_invariants(path)


def test_six_scenario_events(tmp_path):
    # Expect all six exact stock/order outcomes, five audit rows and a replay at step four.
    trace = run_scenario(tmp_path / "scenario.db")
    print(trace, end="")
    assert trace == (Path(__file__).resolve().parents[1] / "docs/trace.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("round_number", range(25))
def test_concurrent_full_reservations(tmp_path, round_number):
    # Expect one 10-unit winner and one availability rejection, regardless of the order that wins.
    path = tmp_path / f"round-{round_number}.db"
    reset(path, concurrency=True)
    check_invariants(path)
    before = snapshot(path)
    barrier = Barrier(2)

    def reserve(order_id):
        service = StockService(path)
        barrier.wait(timeout=5)
        try:
            return service.reserve(SALES, f"R-{order_id}", order_id, 10)
        except ServiceError as error:
            return error.as_json()

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(reserve, ("O-201", "O-202")))

    accepted, = [reply for reply in results if reply["ok"]]
    rejected, = [reply for reply in results if not reply["ok"]]
    assert accepted["result"] == {"requested": 10, "reserved": 10, "unfulfilled": 0}
    assert rejected["error"]["code"] == "INSUFFICIENT_AVAILABLE"
    after = snapshot(path)
    service = StockService(path)
    stock = service.get_stock(SALES)
    assert (stock["on_hand"], stock["quality_held"], stock["reserved"], stock["available"]) == (25, 10, 10, 5)
    winner = accepted["balances"]["order"]["order_id"]
    assert [order for order in after["orders"] if order["order_id"] != winner] == [
        order for order in before["orders"] if order["order_id"] != winner
    ]
    assert [row["request_id"] for row in after["requests"]] == [accepted["request_id"]]
    assert [row["request_id"] for row in after["audit_log"]] == [accepted["request_id"]]
    check_invariants(path)


@pytest.mark.parametrize(("method", "token", "order_id", "quantity", "code"), [
    # Excess dispatch and excess open quantity each report their own limiting balance.
    ("dispatch", WAREHOUSE, "O-100", 31, "EXCEEDS_RESERVED"),
    ("reserve", SALES, "O-102", 26, "EXCEEDS_OPEN_QUANTITY"),
    ("dispatch", WAREHOUSE, "O-100", 0, "VALIDATION_ERROR"),
    ("cancel", SALES, "O-100", 31, "EXCEEDS_CANCELLABLE"),
    ("reserve", SALES, "MISSING", 1, "ORDER_NOT_FOUND"),
    # Opposite roles and absent credentials must be rejected without writes.
    ("dispatch", SALES, "O-100", 1, "FORBIDDEN"),
    ("reserve", WAREHOUSE, "O-101", 1, "FORBIDDEN"),
    ("reserve", None, "O-101", 1, "UNAUTHENTICATED"),
])
def test_service_rejections(db, method, token, order_id, quantity, code):
    operation = getattr(StockService(db), method)
    assert_rejected(db, code, lambda: operation(token, "failed", order_id, quantity))


def test_partial_reservation_with_no_available_stock(db):
    # Expect a zero grant to be rejected and its request ID to remain usable after stock is released.
    service = StockService(db)
    service.reserve(SALES, "R-1", "O-101", 50)
    check_invariants(db)
    service.reserve(SALES, "R-2", "O-102", 10)
    check_invariants(db)
    def request():
        return service.reserve(SALES, "R-3", "O-102", 15, True)

    assert_rejected(db, "INSUFFICIENT_AVAILABLE", request)
    service.cancel(SALES, "C-1", "O-101", 4)
    check_invariants(db)
    reply = request()
    assert reply["result"] == {"requested": 15, "reserved": 4, "unfulfilled": 11}
    assert reply["replayed"] is False
    check_invariants(db)


def test_cancel_dispatched_units(db):
    # Expect 10 dispatched units to stay dispatched and only the 20 remaining units to be cancellable.
    service = StockService(db)
    service.dispatch(WAREHOUSE, "D-1", "O-100", 10)
    check_invariants(db)
    assert_rejected(
        db, "DISPATCHED_UNITS_NOT_CANCELLABLE", lambda: service.cancel(SALES, "C-1", "O-100", 21)
    )
    cancelled = service.cancel(SALES, "C-1", "O-100")
    assert cancelled["result"] == {"cancelled": 20, "released": 20}
    assert cancelled["balances"]["order"]["dispatched"] == 10
    check_invariants(db)


def test_cancel_releases_reserved_before_open(db):
    # Expect cancellation across both pools to release all 10 reserved units and cancel five open units.
    service = StockService(db)
    service.reserve(SALES, "R-1", "O-101", 10)
    check_invariants(db)
    reply = service.cancel(SALES, "C-1", "O-101", 15)
    assert reply["result"] == {"cancelled": 15, "released": 10}
    assert reply["balances"]["order"]["open_unreserved"] == 35
    assert reply["balances"]["stock"]["available"] == 60
    check_invariants(db)


def test_replay_after_another_commit(db):
    # Expect the first dispatch response to survive another dispatch, with live balances supplied separately.
    service = StockService(db)
    original = service.dispatch(WAREHOUSE, "D-1", "O-100", 10)
    check_invariants(db)
    latest = service.dispatch(WAREHOUSE, "D-2", "O-100", 5)
    check_invariants(db)
    before = snapshot(db)
    replay = StockService(db).dispatch(WAREHOUSE, "D-1", "O-100", 10)
    assert replay == {**original, "replayed": True, "current_balances": latest["balances"]}
    assert snapshot(db) == before
    check_invariants(db)


@pytest.mark.parametrize("variation", ("quantity", "partial", "order", "action", "actor"))
def test_request_id_reuse(db, variation):
    # Expect a request ID to be bound to its original payload and actor.
    service = StockService(db)
    service.reserve(SALES, "R-1", "O-101", 1)
    check_invariants(db)
    operations = {
        "quantity": lambda: service.reserve(SALES, "R-1", "O-101", 2),
        "partial": lambda: service.reserve(SALES, "R-1", "O-101", 1, True),
        "order": lambda: service.reserve(SALES, "R-1", "O-102", 1),
        "action": lambda: service.cancel(SALES, "R-1", "O-101", 1),
        "actor": lambda: service.reserve(WAREHOUSE, "R-1", "O-101", 1),
    }
    assert_rejected(db, "REQUEST_ID_REUSED", operations[variation])


@pytest.mark.parametrize(("path", "token", "body", "status", "code"), [
    # Transport errors and domain rejections all use the same error envelope.
    ("/dispatch", SALES, {"quantity": 1}, 403, "FORBIDDEN"),
    ("/reserve", WAREHOUSE, {"quantity": 1}, 403, "FORBIDDEN"),
    ("/reserve", None, {"quantity": 1}, 401, "UNAUTHENTICATED"),
    ("/dispatch", WAREHOUSE, {"quantity": 31}, 409, "EXCEEDS_RESERVED"),
    ("/reserve", SALES, {"quantity": True}, 422, "VALIDATION_ERROR"),
    ("/reserve", SALES, {"quantity": "1"}, 422, "VALIDATION_ERROR"),
    ("/reserve", SALES, {"quantity": 1, "allow_partial": 1}, 422, "VALIDATION_ERROR"),
    ("/reserve", SALES, {}, 422, "VALIDATION_ERROR"),
    ("/reserve", SALES, {"quantity": 1, "order_id": "missing"}, 404, "ORDER_NOT_FOUND"),
])
def test_api_rejections(db, path, token, body, status, code):
    before = snapshot(db)
    with TestClient(create_app(db)) as client:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = client.post(path, json={"request_id": "R-1", "order_id": "O-100", **body}, headers=headers)
    assert response.status_code == status
    reply = response.json()
    assert reply == {"ok": False, "error": reply["error"]}
    assert reply["error"]["code"] == code
    assert reply["error"]["message"] and isinstance(reply["error"]["details"], dict)
    assert snapshot(db) == before
    check_invariants(db)


def test_browser_ui_is_served_at_root(db):
    # Expect the application's root to serve its operator screen as HTML.
    with TestClient(create_app(db)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert page.headers["content-type"].startswith("text/html")
        assert "<h1>Stock reservation and dispatch</h1>" in page.text
        assert '<form id="order-action">' in page.text
        assert 'id="request-id"' not in page.text
        assert 'id="new-order-id"' not in page.text
        assert 'id="partial-control"' not in page.text
        assert client.get("/ui/assets/dashboard.css").status_code == 200
        assert client.get("/ui/assets/dashboard.js").status_code == 200


def test_browser_assigns_ids_and_replays(db):
    # Expect action prefixes, no ID consumed by a rejection, and the same ID on retry.
    sales = {"Authorization": f"Bearer {SALES}"}
    warehouse = {"Authorization": f"Bearer {WAREHOUSE}"}
    with TestClient(create_app(db)) as client:
        def submit(action, headers, **fields):
            body = {"client_key": str(uuid4()), "action": action, "order_id": "O-101", **fields}
            return client.post("/ui/actions", headers=headers, json=body)

        before = snapshot(db)
        denied = submit("reserve", warehouse, quantity=1)
        assert denied.status_code == 403
        rejected = submit("reserve", sales, quantity=51)
        assert rejected.status_code == 409
        assert snapshot(db) == before
        check_invariants(db)

        key = str(uuid4())
        original = submit("reserve", sales, quantity=10, client_key=key)
        assert original.status_code == 200 and original.json()["request_id"] == "R-01"
        check_invariants(db)
        second = submit("reserve", sales, quantity=2)
        assert second.status_code == 200 and second.json()["request_id"] == "R-02"
        check_invariants(db)
        before = snapshot(db)
        replay = submit("reserve", sales, quantity=10, client_key=key)
        assert replay.json() == {
            **original.json(), "replayed": True, "current_balances": second.json()["balances"],
        }
        conflict = submit("reserve", sales, quantity=11, client_key=key)
        assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "REQUEST_ID_REUSED"
        assert snapshot(db) == before
        check_invariants(db)

        dispatched = submit("dispatch", warehouse, quantity=3)
        assert dispatched.status_code == 200 and dispatched.json()["request_id"] == "D-01"
        check_invariants(db)
        cancelled = submit("cancel", sales)
        assert cancelled.status_code == 200 and cancelled.json()["request_id"] == "C-01"
        check_invariants(db)


def test_create_order_and_reserve_in_browser(tmp_path):
    # Expect a fresh demo to omit the old sample orders and accepted creation to reserve atomically.
    path = tmp_path / "demo.db"
    reset(path)
    sales = {"Authorization": f"Bearer {SALES}"}
    warehouse = {"Authorization": f"Bearer {WAREHOUSE}"}
    with TestClient(create_app(path)) as client:
        assert [row["order_id"] for row in client.get("/orders", headers=sales).json()["orders"]] == ["O-100"]
        body = {
            "client_key": str(uuid4()), "action": "reserve", "ordered_qty": 70, "quantity": 70,
        }
        before = snapshot(path)
        forbidden = client.post("/ui/actions", headers=warehouse, json=body)
        assert forbidden.status_code == 403
        rejected = client.post("/ui/actions", headers=sales, json=body)
        assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "INSUFFICIENT_AVAILABLE"
        assert snapshot(path) == before
        check_invariants(path)

        body["quantity"] = 50
        accepted = client.post("/ui/actions", headers=sales, json=body)
        assert accepted.status_code == 200
        reply = accepted.json()
        assert reply["request_id"] == "R-01"
        assert reply["result"] == {
            "requested": 50, "reserved": 50, "unfulfilled": 0, "order_created": True, "ordered_qty": 70,
        }
        assert reply["balances"]["order"]["order_id"] == "O-103"
        assert reply["balances"]["order"]["open_unreserved"] == 20
        assert reply["balances"]["stock"]["available"] == 10
        check_invariants(path)
        before = snapshot(path)
        replay = client.post("/ui/actions", headers=sales, json=body)
        assert replay.json() == {**reply, "replayed": True, "current_balances": reply["balances"]}
        conflict = client.post("/ui/actions", headers=sales, json={**body, "ordered_qty": 71})
        assert conflict.json()["error"]["code"] == "REQUEST_ID_REUSED"
        duplicate = client.post(
            "/ui/actions", headers=sales, json={**body, "client_key": str(uuid4()), "order_id": "O-103"},
        )
        assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "ORDER_ALREADY_EXISTS"
        assert snapshot(path) == before
        check_invariants(path)


def test_concurrent_automatic_order_ids_skip_used_ids(db):
    # Expect simultaneous new orders to get distinct IDs and preserve a manually assigned order.
    service = StockService(db)
    service.reserve(SALES, "manual", "O-103", 1, ordered_qty=2)
    check_invariants(db)
    barrier = Barrier(2)

    def create_order(key):
        barrier.wait(timeout=5)
        return service.submit_browser_action(SALES, key, "reserve", quantity=1, ordered_qty=2)

    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(create_order, (str(uuid4()), str(uuid4()))))
    assert {reply["balances"]["order"]["order_id"] for reply in replies} == {"O-104", "O-105"}
    assert service.get_order(SALES, "O-103")["active_reserved"] == 1
    check_invariants(db)


def test_create_order_through_reserve_api_and_cli(db):
    # Expect the direct API and CLI to accept the same optional new-order quantity.
    with TestClient(create_app(db)) as client:
        response = client.post(
            "/reserve", headers={"Authorization": f"Bearer {SALES}"},
            json={"request_id": "R-10", "order_id": "O-103", "ordered_qty": 12, "quantity": 4},
        )
    assert response.status_code == 200
    assert response.json()["balances"]["order"]["open_unreserved"] == 8
    check_invariants(db)

    cli = subprocess.run(
        [sys.executable, "-m", "app.cli", "--user", "sales1", "reserve", "--request-id", "R-11",
         "--order", "O-104", "--ordered-qty", "8", "--qty", "3"],
        capture_output=True, check=True, text=True, env={**os.environ, "STOCK_DB": str(db)},
    )
    assert json.loads(cli.stdout)["balances"]["order"]["open_unreserved"] == 5
    check_invariants(db)


def test_browser_ids_work_with_existing_database_and_concurrent_actions(db):
    # Expect an older database with a CLI reservation to keep it and allocate two distinct IDs.
    service = StockService(db)
    service.reserve(SALES, "R-01", "O-101", 2)
    check_invariants(db)
    with transaction(db, write=True) as conn:
        conn.execute("DROP TABLE browser_requests")
    barrier = Barrier(2)

    def reserve(order_id):
        barrier.wait(timeout=5)
        return service.submit_browser_action(SALES, str(uuid4()), "reserve", order_id, 1)

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(reserve, ("O-101", "O-102")))
    assert {reply["request_id"] for reply in results} == {"R-02", "R-03"}
    assert {entry["request_id"] for entry in service.get_audit_log(SALES)} == {"R-01", "R-02", "R-03"}
    check_invariants(db)


def test_api_docs_offer_bearer_authorization(db):
    # Expect Swagger UI to offer bearer auth and an authenticated stock request to return JSON.
    with TestClient(create_app(db)) as client:
        assert client.get("/docs").status_code == 200
        schema = client.get("/openapi.json").json()
        assert schema["components"]["securitySchemes"]["HTTPBearer"] == {"type": "http", "scheme": "bearer"}
        assert schema["paths"]["/stock"]["get"]["security"] == [{"HTTPBearer": []}]
        assert client.get("/stock").status_code == 401
        stock = client.get("/stock", headers={"Authorization": f"Bearer {SALES}"})
        assert stock.status_code == 200 and stock.json()["stock"]["available"] == 60


def test_api_success_and_read_routes(db):
    # Expect all endpoints to share balances, with reads allowed for either authenticated role.
    sales = {"Authorization": f"Bearer {SALES}"}
    warehouse = {"Authorization": f"Bearer {WAREHOUSE}"}
    with TestClient(create_app(db)) as client:
        actions = [
            ("reserve", sales, {"quantity": 10}, {"requested": 10, "reserved": 10, "unfulfilled": 0}),
            ("dispatch", warehouse, {"quantity": 8}, {"dispatched": 8}),
            ("cancel", sales, {}, {"cancelled": 42, "released": 2}),
        ]
        for action, headers, fields, expected in actions:
            response = client.post(f"/{action}", headers=headers, json={
                "request_id": action, "order_id": "O-101", **fields,
            })
            assert response.status_code == 200
            reply = response.json()
            assert reply["result"] == expected
            check_invariants(db)
        assert client.get("/stock", headers=warehouse).json() == {"ok": True, "stock": reply["balances"]["stock"]}
        order = client.get("/orders/O-101", headers=sales).json()["order"]
        assert order == reply["balances"]["order"]
        assert order in client.get("/orders", headers=warehouse).json()["orders"]
        audit = client.get("/audit", headers=sales).json()["audit_log"]
        assert [row["action"] for row in audit] == ["reserve", "dispatch", "cancel"]
        assert client.get("/audit").status_code == 401
    check_invariants(db)


def test_commit_survives_restart_and_cli(db):
    # Expect a fresh process to apply the mutation and a second process to read the committed audit.
    env = {**os.environ, "STOCK_DB": str(db)}
    cli = [sys.executable, "-m", "app.cli", "--user", "sales1"]
    reserve = subprocess.run(
        [*cli, "reserve", "--request-id", "CLI-1", "--order", "O-101", "--qty", "3"],
        capture_output=True, check=True, text=True, env=env,
    )
    original = json.loads(reserve.stdout)
    check_invariants(db)
    audit = subprocess.run([*cli, "audit"], capture_output=True, check=True, text=True, env=env)
    assert json.loads(audit.stdout)["audit_log"][0]["request_id"] == "CLI-1"
    service = StockService(db)
    assert service.get_stock(SALES) == original["balances"]["stock"]
    assert service.get_order(SALES, "O-101")["active_reserved"] == 3
    before = snapshot(db)
    assert service.reserve(SALES, "CLI-1", "O-101", 3) == {
        **original, "replayed": True, "current_balances": original["balances"],
    }
    assert snapshot(db) == before
    check_invariants(db)


def test_write_error_rolls_back_prior_updates(db):
    # Expect a database error at the last insert to roll back balances and the request row.
    with transaction(db, write=True) as conn:
        conn.execute("""
            CREATE TRIGGER fail_audit BEFORE INSERT ON audit_log
            BEGIN SELECT RAISE(ABORT, 'test audit failure'); END
        """)
    before = snapshot(db)
    with pytest.raises(sqlite3.IntegrityError, match="test audit failure"):
        StockService(db).reserve(SALES, "R-1", "O-103", 1, ordered_qty=10)
    assert snapshot(db) == before
    check_invariants(db)


@pytest.mark.parametrize("sql", [
    "UPDATE stock SET reserved = -1",
    "UPDATE stock SET reserved = 91",
    "UPDATE orders SET active_reserved = 31 WHERE order_id = 'O-100'",
    "UPDATE orders SET active_reserved = 1.5 WHERE order_id = 'O-100'",
])
def test_database_rejects_invalid_quantities(db, sql):
    # Expect the database itself to reject negative, inconsistent or fractional values.
    before = snapshot(db)
    with pytest.raises(sqlite3.IntegrityError), transaction(db, write=True) as conn:
        conn.execute(sql)
    assert snapshot(db) == before
    check_invariants(db)
