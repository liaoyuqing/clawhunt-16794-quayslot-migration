"""Reservation service skeleton. Implement booking, reschedule and cancel."""
from fastapi import Body, Header
from .common import ApiError, create_app

app = create_app("reservation")


def _todo():
    raise ApiError(501, "NOT_IMPLEMENTED", "reservation workflow is not implemented")


@app.post("/reservations")
def create_reservation(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                       x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/reservations/{reservation_id}/reschedule")
def reschedule_reservation(reservation_id: str, payload: dict = Body(...),
                           x_tenant_id: str | None = Header(default=None),
                           x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.post("/reservations/{reservation_id}/cancel")
def cancel_reservation(reservation_id: str, payload: dict = Body(...),
                       x_tenant_id: str | None = Header(default=None),
                       x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.get("/reservations/{reservation_id}")
def get_reservation(reservation_id: str, x_tenant_id: str | None = Header(default=None),
                    x_tenant_token: str | None = Header(default=None)):
    _todo()


@app.get("/reservations")
def list_reservations(status: str | None = None, window_id: str | None = None,
                      x_tenant_id: str | None = Header(default=None),
                      x_tenant_token: str | None = Header(default=None)):
    _todo()


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8101")), log_level="warning")


if __name__ == "__main__":
    main()
