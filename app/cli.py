import argparse
import json

from app.seed import DEMO_USERS
from app.service import ServiceError, StockService


def main():
    parser = argparse.ArgumentParser(description="Operate the local stock database.")
    parser.add_argument("--user", choices=DEMO_USERS, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("stock", "orders", "audit"):
        actions.add_parser(name)
    actions.add_parser("order").add_argument("--order", required=True)
    for name in ("reserve", "dispatch", "cancel"):
        command = actions.add_parser(name)
        command.add_argument("--request-id", required=True)
        command.add_argument("--order", required=True)
        command.add_argument("--qty", type=int, required=name != "cancel")
        if name == "reserve":
            command.add_argument("--allow-partial", action="store_true")
            command.add_argument("--ordered-qty", type=int, help="Create a new order with this total quantity.")

    args = parser.parse_args()
    service = StockService()
    token = DEMO_USERS[args.user][2]
    try:
        if args.action == "stock":
            result = {"ok": True, "stock": service.get_stock(token)}
        elif args.action == "orders":
            result = {"ok": True, "orders": service.list_orders(token)}
        elif args.action == "order":
            result = {"ok": True, "order": service.get_order(token, args.order)}
        elif args.action == "audit":
            result = {"ok": True, "audit_log": service.get_audit_log(token)}
        elif args.action == "reserve":
            result = service.reserve(
                token, args.request_id, args.order, args.qty, args.allow_partial, ordered_qty=args.ordered_qty,
            )
        elif args.action == "dispatch":
            result = service.dispatch(token, args.request_id, args.order, args.qty)
        else:
            result = service.cancel(token, args.request_id, args.order, args.qty)
    except ServiceError as error:
        print(json.dumps(error.as_json(), indent=2))
        return 1

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
