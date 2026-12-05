from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import UUID4, BaseModel, ConfigDict, Field

from app.service import ServiceError, StockService

STATUS_CODES = {
    "UNAUTHENTICATED": 401,
    "FORBIDDEN": 403,
    "VALIDATION_ERROR": 422,
    "ORDER_NOT_FOUND": 404,
    "ORDER_ALREADY_EXISTS": 409,
    "INSUFFICIENT_AVAILABLE": 409,
    "EXCEEDS_OPEN_QUANTITY": 409,
    "EXCEEDS_RESERVED": 409,
    "EXCEEDS_CANCELLABLE": 409,
    "DISPATCHED_UNITS_NOT_CANCELLABLE": 409,
    "REQUEST_ID_REUSED": 409,
}
bearer = HTTPBearer(auto_error=False)


class ActionBody(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    request_id: str
    order_id: str


class DispatchBody(ActionBody):
    quantity: int


class ReserveBody(DispatchBody):
    allow_partial: bool = False
    ordered_qty: int | None = None


class CancelBody(ActionBody):
    quantity: int | None = None


class BrowserActionBody(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    client_key: UUID4 = Field(strict=False)
    action: Literal["reserve", "dispatch", "cancel"]
    order_id: str | None = None
    quantity: int | None = None
    allow_partial: bool = False
    ordered_qty: int | None = None


async def _token(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    return credentials.credentials.strip() if credentials else None


Token = Annotated[str | None, Depends(_token)]


def create_app(path=None):
    api = FastAPI(title="Stock reservation and dispatch")
    service = StockService(path)
    api.mount("/ui/assets", StaticFiles(directory=Path(__file__).with_name("ui") / "assets"))

    @api.exception_handler(ServiceError)
    async def service_error(_request: Request, error: ServiceError):
        headers = {"WWW-Authenticate": "Bearer"} if error.code == "UNAUTHENTICATED" else None
        return JSONResponse(error.as_json(), status_code=STATUS_CODES[error.code], headers=headers)

    @api.exception_handler(RequestValidationError)
    async def invalid_body(_request: Request, error: RequestValidationError):
        issues = [{"location": item["loc"], "message": item["msg"]} for item in error.errors()]
        reply = ServiceError("VALIDATION_ERROR", "Invalid request.", issues=issues)
        return JSONResponse(reply.as_json(), status_code=422)

    @api.get("/", include_in_schema=False)
    def browser_ui():
        return FileResponse(Path(__file__).with_name("index.html"), media_type="text/html")

    @api.post("/ui/actions", include_in_schema=False)
    def submit_browser_action(body: BrowserActionBody, token: Token):
        return service.submit_browser_action(token, **body.model_dump(mode="json"))

    @api.get("/stock")
    def get_stock(token: Token):
        return {"ok": True, "stock": service.get_stock(token)}

    @api.get("/orders")
    def list_orders(token: Token):
        return {"ok": True, "orders": service.list_orders(token)}

    @api.get("/orders/{id}")
    def get_order(id: str, token: Token):
        return {"ok": True, "order": service.get_order(token, id)}

    @api.get("/audit")
    def get_audit(token: Token):
        return {"ok": True, "audit_log": service.get_audit_log(token)}

    @api.post("/reserve")
    def reserve(body: ReserveBody, token: Token):
        return service.reserve(token, **body.model_dump())

    @api.post("/dispatch")
    def dispatch(body: DispatchBody, token: Token):
        return service.dispatch(token, **body.model_dump())

    @api.post("/cancel")
    def cancel(body: CancelBody, token: Token):
        return service.cancel(token, **body.model_dump())

    return api


app = create_app()
