DROP TABLE IF EXISTS browser_requests;
DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS requests;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS stock;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    user_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('SALES', 'WAREHOUSE')),
    api_token TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE stock (
    product_id TEXT NOT NULL CHECK (product_id = 'M-01'),
    warehouse_id TEXT NOT NULL CHECK (warehouse_id = 'W-01'),
    on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
    quality_held INTEGER NOT NULL CHECK (quality_held BETWEEN 0 AND on_hand),
    reserved INTEGER NOT NULL CHECK (reserved BETWEEN 0 AND on_hand - quality_held),
    PRIMARY KEY (product_id, warehouse_id)
) STRICT;

CREATE TABLE orders (
    order_id TEXT PRIMARY KEY NOT NULL,
    product_id TEXT NOT NULL CHECK (product_id = 'M-01'),
    ordered_qty INTEGER NOT NULL CHECK (ordered_qty >= 0),
    active_reserved INTEGER NOT NULL CHECK (active_reserved >= 0),
    dispatched INTEGER NOT NULL CHECK (dispatched >= 0),
    cancelled INTEGER NOT NULL CHECK (cancelled >= 0),
    CHECK (ordered_qty - active_reserved - dispatched - cancelled >= 0)
) STRICT;

CREATE TABLE requests (
    request_id TEXT PRIMARY KEY NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('reserve', 'dispatch', 'cancel')),
    actor_id TEXT NOT NULL REFERENCES users(user_id),
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    payload_hash TEXT NOT NULL CHECK (length(payload_hash) = 64),
    status TEXT NOT NULL CHECK (status = 'ACCEPTED'),
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    actor_id TEXT NOT NULL REFERENCES users(user_id),
    request_id TEXT NOT NULL UNIQUE REFERENCES requests(request_id),
    action TEXT NOT NULL CHECK (action IN ('reserve', 'dispatch', 'cancel')),
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    on_hand_after INTEGER NOT NULL CHECK (on_hand_after >= 0),
    reserved_after INTEGER NOT NULL CHECK (reserved_after BETWEEN 0 AND on_hand_after)
) STRICT;
