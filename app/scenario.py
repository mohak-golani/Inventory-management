"""Run the assignment scenario in an isolated file database and emit Markdown."""
from pathlib import Path
from tempfile import TemporaryDirectory

from app.seed import DEMO_USERS, reset
from app.service import StockService, assert_invariants

STOCK_KEYS = ("on_hand", "quality_held", "reserved", "available")
ORDER_KEYS = ("ordered_qty", "active_reserved", "dispatched", "cancelled", "open_unreserved")


def _values(record, keys):
    return tuple(record[key] for key in keys)


def _cell(values):
    return " / ".join(map(str, values))


def run_scenario(path):
    reset(path, scenario=True)
    service = StockService(path)
    sales = DEMO_USERS["sales1"][2]
    warehouse = DEMO_USERS["warehouse1"][2]
    events = [
        ("R-01", service.reserve, (sales, "R-01", "O-101", 50)),
        ("R-02", service.reserve, (sales, "R-02", "O-102", 25, True)),
        ("D-01", service.dispatch, (warehouse, "D-01", "O-101", 20)),
        ("D-01 replay", service.dispatch, (warehouse, "D-01", "O-101", 20)),
        ("C-01", service.cancel, (sales, "C-01", "O-101")),
        ("R-03", service.reserve, (sales, "R-03", "O-102", 15)),
    ]
    expected = [
        ((100, 10, 80, 10), (50, 50, 0, 0, 0), (25, 0, 0, 0, 25),
         {"requested": 50, "reserved": 50, "unfulfilled": 0}, False, 1),
        ((100, 10, 90, 0), (50, 50, 0, 0, 0), (25, 10, 0, 0, 15),
         {"requested": 25, "reserved": 10, "unfulfilled": 15}, False, 2),
        ((80, 10, 70, 0), (50, 30, 20, 0, 0), (25, 10, 0, 0, 15),
         {"dispatched": 20}, False, 3),
        ((80, 10, 70, 0), (50, 30, 20, 0, 0), (25, 10, 0, 0, 15),
         {"dispatched": 20}, True, 3),
        ((80, 10, 40, 30), (50, 0, 20, 30, 0), (25, 10, 0, 0, 15),
         {"cancelled": 30, "released": 30}, False, 4),
        ((80, 10, 55, 15), (50, 0, 20, 30, 0), (25, 25, 0, 0, 0),
         {"requested": 15, "reserved": 15, "unfulfilled": 0}, False, 5),
    ]
    lines = [
        "# Assignment scenario trace",
        "",
        "Stock values are on hand / quality held / reserved / available.",
        "Order values are ordered / active reserved / dispatched / cancelled / open unreserved.",
        "A dash means unfulfilled quantity does not apply to the action.",
        "",
        "| Event | Stock | O-100 | O-101 | O-102 | Result | Unfulfilled | Replayed | Audit rows |",
        "| --- | --- | --- | --- | --- | --- | ---: | --- | ---: |",
    ]
    dispatch = None
    for (label, operation, args), outcome in zip(events, expected, strict=True):
        reply = operation(*args)
        stock = service.get_stock(sales)
        orders = service.list_orders(sales)
        stock_values = _values(stock, STOCK_KEYS)
        first, second, third = (_values(order, ORDER_KEYS) for order in orders)
        result = reply["result"]
        replayed = reply["replayed"]
        audits = len(service.get_audit_log(sales))
        assert reply["ok"] and reply["request_id"] == args[1]
        assert first == (30, 30, 0, 0, 0)
        assert (stock_values, second, third, result, replayed, audits) == outcome
        assert_invariants(stock, orders)
        current = {"stock": stock, "order": service.get_order(sales, args[2])}
        if replayed:
            assert reply == {**dispatch, "replayed": True, "current_balances": current}
        else:
            assert reply["balances"] == current
        if label == "D-01":
            dispatch = reply

        result_text = ", ".join(f"{key} {value}" for key, value in result.items() if key != "unfulfilled")
        cells = [label, _cell(stock_values), _cell(first), _cell(second), _cell(third),
                 result_text, str(result.get("unfulfilled", "—")), str(replayed).lower(), str(audits)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main():
    with TemporaryDirectory() as directory:
        print(run_scenario(Path(directory) / "scenario.db"), end="")


if __name__ == "__main__":
    main()
