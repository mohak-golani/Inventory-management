# Design explanation

## Stock and order balances

The stock row represents one product at one warehouse. On hand counts every physical unit, including units on quality hold and units already promised to an order. Quality holds and reservations are disjoint, so subtracting both from on hand gives the quantity that Sales can promise. Open unreserved quantity is the part of an order that has yet to be reserved, dispatched, or cancelled. The service calculates both values from the stored quantities each time it reads a balance. The request log stores historical response snapshots for replay.

Each action moves quantities between well-defined buckets. A reservation moves units from open unreserved to active reserved and raises the stock reservation by the same amount. A dispatch moves units from active reserved to dispatched. It lowers physical stock and stock reservations together, so availability stays constant. A cancellation moves undispatched units to cancelled, taking from active reserved first. If the cancellation extends into open unreserved quantity, that portion reduces open demand without releasing additional stock. The order's recorded dispatched count stays fixed during cancellation.

## Atomic updates

Each write opens a fresh SQLite connection and starts with `BEGIN IMMEDIATE`. Authentication, request checks, order lookup, and quantity checks occur while the transaction is active. The service updates the order and stock, checks their invariants, builds the response, and writes the accepted request and audit entry. The transaction context commits before handing the response to the caller. If any step raises an exception, it rolls back the transaction and closes the connection. A failed write to the audit table therefore rolls back earlier balance changes and the stored response as well.

The tests exercise that failure by installing a temporary test trigger that rejects the audit insert. The trigger fires after the other writes have executed. The test compares snapshots of stock, orders, requests, and the audit log before and after the failure. Similar snapshots verify that business rejections leave all four tables unchanged. Only accepted actions are stored, so a failed attempt leaves its request ID available for use when the caller can satisfy the rules. The audit entry records the applied amount, the actor and order, and the stock totals after the action.

## Preventing overselling

`BEGIN IMMEDIATE` acquires SQLite's write lock before the service reads availability. A competing writer waits for the current transaction to finish, subject to the connection's five-second busy timeout. It then reads the committed balances and calculates its own limit. The reservation calculation takes the smaller of the open order quantity and available stock. A full reservation succeeds only if that limit covers the request. A partial reservation succeeds if it can grant at least one unit, and returns the remainder explicitly.

The concurrency test starts two threads behind a barrier. Each thread calls the service using its own connection to the same file. The two orders each have ten open units, while stock has fifteen available. The first transaction to acquire the write lock can take ten. The second reads five available and returns an availability error. The test repeats the race 25 times, accepts either winner, and verifies the final stock, losing order, and single audit and request rows in every round. Each test uses real SQLite writes with the same transaction code as the API and CLI.

The service checks the order equation, the stock bounds, and equality between stock reserved and the sum of order reservations. SQLite strict tables and quantity checks give each stock and order row its own protection against fractional, negative, and inconsistent values. The service checks the cross-order total while it holds the writer lock because that total depends on several rows.

## Duplicate requests and response history

A caller supplies a request ID that serves as the primary key of the accepted request table. The service serializes an ordered JSON array containing the action, order ID, quantity, and partial flag, and hashes its UTF-8 bytes with SHA-256. Defaults are resolved before hashing, so an omitted partial flag and explicit false produce the same reservation fingerprint. An omitted cancellation quantity and explicit JSON null likewise produce the same fingerprint. The saved action and actor ID are compared alongside the hash, binding an accepted ID to one actor and one operation.

Sales can supply the ordered quantity when reserving for a new order. The service includes that quantity in the request fingerprint and inserts the order within the reservation transaction. If the reservation fails, the order insert rolls back with it.

The lookup runs inside the same write transaction as a new acceptance. A duplicate that arrives while the first call is committing will see the accepted row when it acquires the write lock. If all identifiers match, it returns the saved response with a replay flag and adds current balances. An ID used by a different actor or for different action details receives a request ID conflict. A caller can therefore recover the response after a lost connection without applying the action twice.

The response's `result` and `balances` describe what the original action did and the totals immediately afterward. The replay's `current_balances` shows the stock and target order at the time of the replay. For example, replaying a ten-unit dispatch after a later five-unit dispatch still reports ten dispatched in the original result. The current order balance reflects both dispatches. This behavior is checked separately from the scenario's immediate dispatch replay.

## Interface and implementation choices

The API and CLI share a service module. FastAPI validates the basic JSON shape and translates service errors to HTTP status codes. The CLI parses typed arguments and supplies the corresponding demo token, then displays the same service results. The service owns authentication, role permissions, the quantity rules, and the transaction. Keeping these decisions together gives the two interfaces consistent outcomes. The local seed command creates either the walkthrough dataset or the data for the concurrency case.

SQLite keeps the prototype runnable without a server process beyond the optional HTTP API. WAL allows readers to continue while a mutation is in progress. The small dataset makes it straightforward to check the sum of all active reservations inside every mutation. A persistence test applies a reservation in one CLI process, reads the audit in a second process, and checks that a fresh service connection can still replay the original request.

## Actual time spent

[To be completed by the author.]

## Limitations

[To be completed by the author.]

## AI contributions

[To be completed by the author.]

## Verification

[To be completed by the author.]
