# Architecture

```mermaid
flowchart LR
    HTTP["HTTP client"] --> API["Uvicorn and FastAPI<br/>Parse bearer token and JSON"]
    Browser["Browser UI"] --> API
    User["Local operator"] --> CLI["argparse CLI<br/>Select demo identity"]
    API --> Service["StockService<br/>Authenticate, authorize, validate, apply"]
    CLI --> Service
    Scenario["Scenario script and tests"] --> Service
    Service --> SQLite["SQLite file in WAL mode<br/>Fresh connection for each operation"]
    Seed["Seed / reset command"] --> SQLite
    SQLite --- Tables["Users, stock, orders, requests, audit log"]
```

The service starts mutations with `BEGIN IMMEDIATE`. It authenticates the user, validates the request, checks for a prior acceptance, and checks the role. For a new action it reads balances, applies quantity changes, checks invariants, and inserts the request and audit rows. The connection commits before returning the response. An exception rolls back the transaction.

A replay reads the stored response and the current stock and target order in the same transaction. Read endpoints each use a read transaction and return their own SQLite snapshot. Separate HTTP calls can observe different commits.

For browser submissions, the same write transaction selects the first unused request ID for the action's prefix and stores the browser retry key with the accepted request. For new browser orders it also assigns the first unused order ID starting at O-103. Retries recover the original IDs from the accepted request. Direct API and CLI callers provide their own order and request IDs.

The seed command initializes WAL and loads either of the two datasets. The constraints live in [schema.sql](../app/schema.sql), and the mutation logic lives in [service.py](../app/service.py).
