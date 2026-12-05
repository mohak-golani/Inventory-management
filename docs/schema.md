# SQLite schema

Each table uses SQLite `STRICT` typing. Write connections enable foreign keys, and each connection uses a five-second busy timeout. The reset command sets the database to WAL mode.

| Table | Columns | Constraints and meaning |
| --- | --- | --- |
| `users` | `user_id`, `name`, `role`, `api_token` | User ID is the primary key. Roles are SALES and WAREHOUSE. Tokens are unique. |
| `stock` | `product_id`, `warehouse_id`, `on_hand`, `quality_held`, `reserved` | The composite primary key and fixed ID checks allow a single M-01/W-01 row. All counts are nonnegative. Held plus reserved is bounded by on hand. |
| `orders` | `order_id`, `product_id`, `ordered_qty`, `active_reserved`, `dispatched`, `cancelled` | Order ID is the primary key and the product is fixed to M-01. Counts are nonnegative and the three allocations sum to at most ordered quantity. |
| `requests` | `request_id`, `action`, `actor_id`, `order_id`, `payload_hash`, `status`, `response_json`, `created_at` | Request ID is the primary key. Actor and order reference existing records. The status is ACCEPTED, and the action is reserve, dispatch, or cancel. The UTC timestamp is set at insertion. |
| `audit_log` | `id`, `ts`, `actor_id`, `request_id`, `action`, `order_id`, `quantity`, `on_hand_after`, `reserved_after` | ID is the integer primary key. The request ID is a unique foreign key. Actor and order reference existing records. The applied quantity is positive and reserved after is between zero and on hand after. The timestamp is UTC. |
| `browser_requests` | `client_key`, `request_id` | Maps a browser submission's retry key to its accepted request ID, a unique foreign key. The app creates this table on first use for databases seeded before the browser workflow was added. |

The service derives both balances below when reading their source rows.

```text
available = on_hand - quality_held - reserved
open_unreserved = ordered_qty - dispatched - cancelled - active_reserved
```

The service also checks the cross-row invariant `stock.reserved = sum(orders.active_reserved)` inside every mutation transaction. Row-level checks enforce the quantities within each stock or order row. Historical response snapshots in `requests.response_json` contain the derived balances as returned to the caller at acceptance.
