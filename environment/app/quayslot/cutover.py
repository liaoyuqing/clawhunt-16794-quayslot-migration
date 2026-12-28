"""Cutover service skeleton. Implement relay, shadow, compensation and phases."""
from fastapi import Body, Header
from .common import ApiError, create_app

app = create_app("cutover")


def _todo():
    raise ApiError(501, "NOT_IMPLEMENTED", "cutover workflow is not implemented")


@app.post("/outbox/relay")
def outbox_relay(payload: dict = Body(default={}), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.get("/cutover/state")
def cutover_state(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/cutover/phase")
def set_phase(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
              x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/reconcile/shadow")
def shadow_compare(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                   x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/reconcile/compensate")
def compensate(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
               x_tenant_token: str | None = Header(default=None)):
    _todo()


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8104")), log_level="warning")


if __name__ == "__main__":
    main()
