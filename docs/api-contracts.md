# API contracts

Send `Authorization: Bearer <token>` on every endpoint. Send JSON to POST endpoints. Both roles may call the reads, and all successful responses use HTTP 200.

## Reads

| Endpoint | Success fields alongside `ok: true` |
| --- | --- |
| `GET /stock` | `stock` with `product_id`, `warehouse_id`, `on_hand`, `quality_held`, `reserved`, `available` |
| `GET /orders` | `orders`, an array sorted by order ID |
| `GET /orders/{id}` | `order` with `order_id`, `product_id`, `ordered_qty`, `active_reserved`, `dispatched`, `cancelled`, `open_unreserved` |
| `GET /audit` | `audit_log`, an array sorted by audit ID with `id`, `ts`, `actor_id`, `request_id`, `action`, `order_id`, `quantity`, `on_hand_after`, `reserved_after` |

The order list uses the same order shape as the single-order endpoint. Audit quantity is the quantity applied by the action, including the total cancelled for cancellation.

## Mutations

Each body requires nonblank string `request_id` and `order_id`. Explicit quantities are positive JSON integers. A boolean or numeric string in a quantity field yields a validation error. Extra fields yield a validation error.

| Endpoint | Role | Body fields in addition to IDs | Result fields |
| --- | --- | --- | --- |
| `POST /reserve` | SALES | Required `quantity`; boolean `allow_partial` defaults to false; optional `ordered_qty` creates the order | `requested`, `reserved`, `unfulfilled`; for a new order, also `order_created` and `ordered_qty` |
| `POST /dispatch` | WAREHOUSE | Required `quantity` | `dispatched` |
| `POST /cancel` | SALES | Optional `quantity`; omission or JSON null cancels all remaining undispatched units | `cancelled`, `released` |

For a new order, provide a positive integer `ordered_qty` with an unused order ID. The order and reservation commit in the same transaction, so a rejected reservation leaves no order behind. Omit `ordered_qty` to reserve on an existing order.

Example reservation request and response from the assignment scenario seed.

```json
{"request_id":"R-01","order_id":"O-101","quantity":50,"allow_partial":false}
```

```json
{
  "ok": true,
  "request_id": "R-01",
  "action": "reserve",
  "result": {"requested": 50, "reserved": 50, "unfulfilled": 0},
  "replayed": false,
  "balances": {
    "stock": {"product_id":"M-01","warehouse_id":"W-01","on_hand":100,"quality_held":10,"reserved":80,"available":10},
    "order": {"order_id":"O-101","product_id":"M-01","ordered_qty":50,"active_reserved":50,"dispatched":0,"cancelled":0,"open_unreserved":0}
  }
}
```

An identical repeat by the same actor returns the stored response with `replayed: true` and an added `current_balances` object with the same shape as `balances`. The stored `result` and `balances` describe the original acceptance. Use a new request ID to request an additional reservation for units left unfulfilled.

## Errors

```json
{
  "ok": false,
  "error": {
    "code": "EXCEEDS_RESERVED",
    "message": "Dispatch exceeds the active reservation.",
    "details": {"requested": 31, "active_reserved": 30}
  }
}
```

| HTTP | Code | When returned |
| ---: | --- | --- |
| 401 | `UNAUTHENTICATED` | The bearer token is missing, malformed, or unknown. The response includes `WWW-Authenticate: Bearer`. |
| 403 | `FORBIDDEN` | The actor's role lacks permission for the action. |
| 404 | `ORDER_NOT_FOUND` | The order ID does not exist on a single-order read or mutation. |
| 422 | `VALIDATION_ERROR` | The body is malformed or a field has an invalid type, value, or presence. |
| 409 | `REQUEST_ID_REUSED` | An accepted request with the same ID belongs to a different actor, action, or payload. |
| 409 | `ORDER_ALREADY_EXISTS` | The order ID supplied with `ordered_qty` is already in use. |
| 409 | `EXCEEDS_OPEN_QUANTITY` | A full reservation exceeds open quantity, or no open quantity remains for a partial reservation. This check takes precedence when both limits are exceeded. |
| 409 | `INSUFFICIENT_AVAILABLE` | Stock cannot cover a full reservation, or no stock is available for a partial reservation on an open order. |
| 409 | `EXCEEDS_RESERVED` | Dispatch quantity exceeds the order's active reservation. |
| 409 | `EXCEEDS_CANCELLABLE` | Cancellation exceeds total non-cancelled units, or the order has zero cancellable units and zero dispatched units. |
| 409 | `DISPATCHED_UNITS_NOT_CANCELLABLE` | A cancellation of up to the total non-cancelled units would reach dispatched units, or cancel-all finds zero remaining units on an order with dispatched units. |

FastAPI validates the body shape before entering the service. For a well-formed mutation, the service authenticates, validates field values, checks request ID reuse, authorizes, and evaluates the order and stock. Failed mutations add zero request or audit rows.
