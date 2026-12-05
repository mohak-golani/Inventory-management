# Assignment 02 · Stock reservation and dispatch

A local prototype for whole units of M-01, a 300 × 200 × 150 mm corrugated box at warehouse W-01. Sales reserves and cancels quantities. Warehouse dispatches reserved units. Both roles can inspect stock, orders, and audit history.

## Setup and run

Use Python 3.11 or newer with SQLite 3.37 or newer for strict tables. Run commands from the repository root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.seed --reset
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`.

The reset command replaces the selected database's application tables and data. The default file is `stock.db` in the working directory. Set `STOCK_DB` to a different file path and use the same setting for the seed command, API, and CLI.

Python and its standard-library `sqlite3` keep the service local and easy to inspect. SQLite's WAL mode allows readers to continue while a writer is active, and `BEGIN IMMEDIATE` serializes changes to the shared stock row. FastAPI and Uvicorn provide the HTTP interface. The standard-library `argparse` CLI calls the same service directly, so the CLI works without a running server. Pytest and HTTPX cover the service and HTTP interface. The requirements file pins direct and transitive dependencies. The stack uses no paid services.

## Demo identities

| CLI user | Role | API bearer token |
| --- | --- | --- |
| `sales1` | SALES | `demo-sales-token` |
| `warehouse1` | WAREHOUSE | `demo-warehouse-token` |

The tokens are public demo credentials. The local CLI chooses the seed token for the selected user.

Open [the browser app](http://127.0.0.1:8000/) to view stock, orders, and audit history. Choose **Sales** to create an order and reserve stock, reserve stock on an existing order, or cancel. For **Create order and reserve**, enter the total units ordered and the units to reserve now. The server assigns the first unused order ID starting at `O-103` when the reservation succeeds. Browser reservations use the server's full-quantity default. Choose **Warehouse** to dispatch. The result and audit history show the assigned order and request IDs.

To call individual endpoints from [the interactive API docs](http://127.0.0.1:8000/docs), click **Authorize** and enter a demo token. Close the dialog, expand an endpoint, and click **Try it out** followed by **Execute**.

```sh
curl -H 'Authorization: Bearer demo-sales-token' http://127.0.0.1:8000/stock
python -m app.cli --user sales1 stock
python -m app.cli --user sales1 orders
python -m app.cli --user sales1 reserve --request-id R-01 --order O-103 --ordered-qty 50 --qty 30
python -m app.cli --user sales1 order --order O-103
python -m app.cli --user sales1 reserve --request-id R-02 --order O-103 --qty 20 --allow-partial
python -m app.cli --user warehouse1 dispatch --request-id D-01 --order O-103 --qty 20
python -m app.cli --user sales1 cancel --request-id C-01 --order O-103
python -m app.cli --user sales1 audit
```

Omit `--qty` on cancellation to cancel all remaining undispatched units. CLI service errors print the API error envelope and exit with status 1.

## Scenario and tests

```sh
python -m app.scenario
python -m pytest -q
python -m pytest -q -s -k six_scenario_events
python -m pytest -q -k concurrent_full_reservations
```

The default demo seed starts with O-100. The scenario and tests seed isolated file databases with their own datasets. To load the original three orders into a database for a manual walkthrough, run `python -m app.seed --reset --scenario`. The scenario script prints the Markdown table checked into [the scenario trace](docs/trace.md). Regenerate it with `python -m app.scenario > docs/trace.md`.

The concurrency test runs 25 races with two threads and a barrier. Each race starts with 15 available, and both orders request 10 with partial reservations disabled. Every race must finish with one successful reservation, one availability rejection, and five units available. To seed the same inventory and orders for manual use, run `python -m app.seed --reset --concurrency`.

Only accepted actions write a request row and an audit row. A rejected action leaves all four tables unchanged and its request ID is available for another attempt. Repeating the same accepted request returns its stored result and original balances, plus current balances in a separate field.

- [Architecture](docs/architecture.md)
- [Schema](docs/schema.md)
- [API contracts](docs/api-contracts.md)
- [Design explanation](docs/explanation.md)
