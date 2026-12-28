"""Quota service skeleton. Implement quota snapshots, capacity and reconciliation."""
from fastapi import Body, Header
from .common import ApiError, create_app

app = create_app("quota")


def _todo():
    raise ApiError(501, "NOT_IMPLEMENTED", "quota workflow is not implemented")


@app.get("/quotas")
def list_quotas(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.get("/quotas/{window_id}")
def get_quota(window_id: str, x_tenant_id: str | None = Header(default=None),
              x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/quotas/{window_id}/capacity")
def set_capacity(window_id: str, payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/quotas/reconcile")
def reconcile_quotas(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                     x_tenant_token: str | None = Header(default=None)):
    _todo()


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8102")), log_level="warning")


if __name__ == "__main__":
    main()
