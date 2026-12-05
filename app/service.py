import hashlib
import json

from app.db import PRODUCT, WAREHOUSE, ensure_browser_requests, transaction

ACTION_PREFIXES = {"reserve": "R", "dispatch": "D", "cancel": "C"}
SQLITE_MAX_INTEGER = 2**63 - 1


class ServiceError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.details = details

    def as_json(self):
        return {
            "ok": False,
            "error": {"code": self.code, "message": str(self), "details": self.details},
        }


def _authenticate(conn, token):
    user = conn.execute("SELECT * FROM users WHERE api_token = ?", (token,)).fetchone()
    if user is None:
        raise ServiceError("UNAUTHENTICATED", "A valid bearer token is required.")
    return user


def _stock(conn):
    row = conn.execute(
        "SELECT * FROM stock WHERE product_id = ? AND warehouse_id = ?", (PRODUCT, WAREHOUSE)
    ).fetchone()
    stock = dict(row)
    stock["available"] = stock["on_hand"] - stock["quality_held"] - stock["reserved"]
    return stock


def _order_view(row):
    order = dict(row)
    order["open_unreserved"] = (
        order["ordered_qty"] - order["active_reserved"] - order["dispatched"] - order["cancelled"]
    )
    return order


def _order(conn, order_id):
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        raise ServiceError("ORDER_NOT_FOUND", "Order does not exist.", order_id=order_id)
    return _order_view(row)


def _orders(conn):
    return [_order_view(row) for row in conn.execute("SELECT * FROM orders ORDER BY order_id")]


def assert_invariants(stock, orders):
    assert stock["available"] == stock["on_hand"] - stock["quality_held"] - stock["reserved"]
    assert stock["quality_held"] >= 0 and stock["reserved"] >= 0 and stock["available"] >= 0
    assert stock["quality_held"] + stock["reserved"] <= stock["on_hand"]
    for order in orders:
        parts = [order[key] for key in ("active_reserved", "dispatched", "cancelled", "open_unreserved")]
        assert all(part >= 0 for part in parts) and sum(parts) == order["ordered_qty"]
    assert stock["reserved"] == sum(order["active_reserved"] for order in orders)


def _balances(conn, order_id):
    return {"stock": _stock(conn), "order": _order(conn, order_id)}


def _validate(action, request_id, order_id, quantity, allow_partial, ordered_qty, *, generate_order_id=False):
    identifiers = {"request_id": request_id}
    if not generate_order_id:
        identifiers["order_id"] = order_id
    for field, value in identifiers.items():
        if not isinstance(value, str) or not value.strip():
            raise ServiceError("VALIDATION_ERROR", f"{field} must be a nonblank string.", field=field)
    if not (action == "cancel" and quantity is None):
        if type(quantity) is not int or quantity <= 0:
            raise ServiceError("VALIDATION_ERROR", "Quantity must be a positive integer.", field="quantity")
    if action == "reserve" and type(allow_partial) is not bool:
        raise ServiceError("VALIDATION_ERROR", "allow_partial must be a boolean.", field="allow_partial")
    if ordered_qty is not None and (
        action != "reserve" or type(ordered_qty) is not int or not 1 <= ordered_qty <= SQLITE_MAX_INTEGER
    ):
        raise ServiceError(
            "VALIDATION_ERROR", "Ordered quantity must be a positive whole number for a new reservation.",
            field="ordered_qty", maximum=SQLITE_MAX_INTEGER,
        )


def _create_order(conn, order_id, ordered_qty):
    if conn.execute("SELECT 1 FROM orders WHERE order_id = ?", (order_id,)).fetchone() is not None:
        raise ServiceError("ORDER_ALREADY_EXISTS", "This order ID already exists.", order_id=order_id)
    conn.execute(
        "INSERT INTO orders (order_id, product_id, ordered_qty, active_reserved, dispatched, cancelled) "
        "VALUES (?, ?, ?, 0, 0, 0)", (order_id, PRODUCT, ordered_qty),
    )


def _next_order_id(conn):
    used = {row["order_id"] for row in conn.execute(
        "SELECT order_id FROM orders WHERE order_id GLOB 'O-*'"
    )}
    number = 103  # O-101 and O-102 were removed from the demo.
    while f"O-{number}" in used:
        number += 1
    return f"O-{number}"


def _browser_request_id(conn, client_key, action):
    # Create the lookup table on demand for databases seeded before the browser workflow.
    ensure_browser_requests(conn)
    saved = conn.execute(
        "SELECT request_id FROM browser_requests WHERE client_key = ?", (client_key,)
    ).fetchone()
    if saved is not None:
        return saved["request_id"]

    prefix = ACTION_PREFIXES[action]
    used = {row["request_id"] for row in conn.execute(
        "SELECT request_id FROM requests WHERE request_id GLOB ?", (f"{prefix}-*",)
    )}
    number = 1
    while f"{prefix}-{number:02d}" in used:
        number += 1
    return f"{prefix}-{number:02d}"


def _reserve(conn, order, stock, quantity, allow_partial):
    open_qty = order["open_unreserved"]
    available = stock["available"]
    granted = min(quantity, open_qty, available)
    details = {"requested": quantity, "open_unreserved": open_qty, "available": available}
    if (not allow_partial and quantity > open_qty) or open_qty == 0:
        raise ServiceError("EXCEEDS_OPEN_QUANTITY", "Order has too few open units.", **details)
    if granted == 0 or (not allow_partial and granted < quantity):
        raise ServiceError("INSUFFICIENT_AVAILABLE", "Too few units are available.", **details)

    conn.execute("UPDATE orders SET active_reserved = active_reserved + ? WHERE order_id = ?",
                 (granted, order["order_id"]))
    conn.execute("UPDATE stock SET reserved = reserved + ?", (granted,))
    return granted, {"requested": quantity, "reserved": granted, "unfulfilled": quantity - granted}


def _dispatch(conn, order, quantity):
    if quantity > order["active_reserved"]:
        raise ServiceError(
            "EXCEEDS_RESERVED", "Dispatch exceeds the active reservation.",
            requested=quantity, active_reserved=order["active_reserved"],
        )
    conn.execute(
        "UPDATE orders SET active_reserved = active_reserved - ?, dispatched = dispatched + ? "
        "WHERE order_id = ?", (quantity, quantity, order["order_id"]),
    )
    conn.execute("UPDATE stock SET on_hand = on_hand - ?, reserved = reserved - ?", (quantity, quantity))
    return quantity, {"dispatched": quantity}


def _cancel(conn, order, quantity):
    remaining = order["ordered_qty"] - order["dispatched"] - order["cancelled"]
    cancelled = remaining if quantity is None else quantity
    if cancelled == 0 or cancelled > remaining:
        details = {"requested": quantity, "cancellable": remaining, "dispatched": order["dispatched"]}
        if order["dispatched"] and (
            quantity is None or quantity <= order["ordered_qty"] - order["cancelled"]
        ):
            raise ServiceError(
                "DISPATCHED_UNITS_NOT_CANCELLABLE", "Dispatched units cannot be cancelled.", **details,
            )
        raise ServiceError("EXCEEDS_CANCELLABLE", "Order has too few cancellable units.", **details)

    released = min(cancelled, order["active_reserved"])
    conn.execute(
        "UPDATE orders SET active_reserved = active_reserved - ?, cancelled = cancelled + ? "
        "WHERE order_id = ?", (released, cancelled, order["order_id"]),
    )
    conn.execute("UPDATE stock SET reserved = reserved - ?", (released,))
    return cancelled, {"cancelled": cancelled, "released": released}


class StockService:
    def __init__(self, path=None):
        self.path = path

    def reserve(self, token, request_id, order_id, quantity, allow_partial=False, *, ordered_qty=None):
        return self._mutate(token, "reserve", request_id, order_id, quantity, allow_partial, ordered_qty=ordered_qty)

    def dispatch(self, token, request_id, order_id, quantity):
        return self._mutate(token, "dispatch", request_id, order_id, quantity)

    def cancel(self, token, request_id, order_id, quantity=None):
        return self._mutate(token, "cancel", request_id, order_id, quantity)

    def submit_browser_action(
        self, token, client_key, action, order_id=None, quantity=None, allow_partial=False, ordered_qty=None,
    ):
        partial_flag = allow_partial if action == "reserve" else None
        return self._mutate(
            token, action, None, order_id, quantity, partial_flag, client_key=client_key, ordered_qty=ordered_qty,
        )

    def _mutate(
        self, token, action, request_id, order_id, quantity, allow_partial=None, *, client_key=None, ordered_qty=None,
    ):
        with transaction(self.path, write=True) as conn:
            user = _authenticate(conn, token)
            if client_key is not None:
                request_id = _browser_request_id(conn, client_key, action)
            generate_order_id = (
                client_key is not None and action == "reserve" and order_id is None and ordered_qty is not None
            )
            _validate(
                action, request_id, order_id, quantity, allow_partial, ordered_qty, generate_order_id=generate_order_id,
            )
            payload = [action, order_id, quantity, allow_partial]
            if ordered_qty is not None:
                payload.append(ordered_qty)
            canonical = json.dumps(payload, separators=(",", ":"))
            payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            saved = conn.execute("SELECT * FROM requests WHERE request_id = ?", (request_id,)).fetchone()
            if saved is not None and (saved["action"], saved["actor_id"], saved["payload_hash"]) != (
                action, user["user_id"], payload_hash,
            ):
                raise ServiceError(
                    "REQUEST_ID_REUSED", "Request ID already belongs to another action, actor or payload.",
                    request_id=request_id,
                )

            required_role = "WAREHOUSE" if action == "dispatch" else "SALES"
            if user["role"] != required_role:
                raise ServiceError("FORBIDDEN", "This role cannot perform the action.", required_role=required_role)

            if saved is not None:
                order_id = saved["order_id"]
            elif ordered_qty is not None:
                if generate_order_id:
                    order_id = _next_order_id(conn)
                _create_order(conn, order_id, ordered_qty)
            before = _balances(conn, order_id)
            assert_invariants(before["stock"], _orders(conn))
            if saved is not None:
                response = json.loads(saved["response_json"])
                response.update(replayed=True, current_balances=before)
                return response

            order, stock = before["order"], before["stock"]
            if action == "reserve":
                applied, result = _reserve(conn, order, stock, quantity, allow_partial)
                if ordered_qty is not None:
                    result["order_created"] = True
                    result["ordered_qty"] = ordered_qty
            elif action == "dispatch":
                applied, result = _dispatch(conn, order, quantity)
            else:
                applied, result = _cancel(conn, order, quantity)

            balances = _balances(conn, order_id)
            assert_invariants(balances["stock"], _orders(conn))
            response = {
                "ok": True, "request_id": request_id, "action": action,
                "result": result, "replayed": False, "balances": balances,
            }
            conn.execute(
                "INSERT INTO requests (request_id, action, actor_id, order_id, payload_hash, status, response_json) "
                "VALUES (?, ?, ?, ?, ?, 'ACCEPTED', ?)",
                (request_id, action, user["user_id"], order_id, payload_hash, json.dumps(response)),
            )
            if client_key is not None:
                conn.execute("INSERT INTO browser_requests VALUES (?, ?)", (client_key, request_id))
            conn.execute(
                "INSERT INTO audit_log (actor_id, request_id, action, order_id, quantity, on_hand_after, reserved_after) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user["user_id"], request_id, action, order_id, applied,
                 balances["stock"]["on_hand"], balances["stock"]["reserved"]),
            )
            return response

    def get_stock(self, token):
        with transaction(self.path) as conn:
            _authenticate(conn, token)
            return _stock(conn)

    def get_order(self, token, order_id):
        with transaction(self.path) as conn:
            _authenticate(conn, token)
            return _order(conn, order_id)

    def list_orders(self, token):
        with transaction(self.path) as conn:
            _authenticate(conn, token)
            return _orders(conn)

    def get_audit_log(self, token):
        with transaction(self.path) as conn:
            _authenticate(conn, token)
            return [dict(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]
