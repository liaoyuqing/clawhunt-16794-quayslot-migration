"""Crane service skeleton. Implement shift capacity, overlap and reassignment."""
from fastapi import Body, Header
from .common import ApiError, create_app

app = create_app("crane")


def _todo():
    raise ApiError(501, "NOT_IMPLEMENTED", "crane workflow is not implemented")


@app.get("/shifts")
def list_shifts(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.get("/crane-orders")
def list_orders(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/crane-orders")
def create_order(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/crane-orders/{order_id}/cancel")
def cancel_order(order_id: str, payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/crane-orders/{order_id}/reassign")
def reassign_order(order_id: str, payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                   x_tenant_token: str | None = Header(default=None)):
    _todo()


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8103")), log_level="warning")


if __name__ == "__main__":
    main()
