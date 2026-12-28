"""Group 4: crane shift capacity, overlap exclusion and reassignment."""
from qhelpers import ensure_booked, error_code

T1 = "2026-01-05T01:00:00Z"
T2 = "2026-01-05T02:00:00Z"
T3 = "2026-01-05T03:00:00Z"
T4 = "2026-01-05T04:00:00Z"


def _order(api, request_id, reservation_id, crane_id="c-a-1", shift_id="sh-a-c1-0105-day",
           start=T1, end=T2, moves=1, tenant="alpha"):
    return api.post("crane", "/crane-orders", tenant=tenant, json={
        "request_id": request_id, "reservation_id": reservation_id, "crane_id": crane_id,
        "shift_id": shift_id, "starts_at": start, "ends_at": end, "moves": moves,
    })


def test_shift_capacity_never_exceeded(api):
    rid = ensure_booked(api, "cr-1", "QSCU1000501")
    first = _order(api, "cr-o1", rid, start=T1, end=T2, moves=2)
    assert first.status_code == 201, first.text
    assert first.json()["shift_used_moves"] == 2
    second = _order(api, "cr-o2", rid, start=T2, end=T3, moves=2)
    assert second.status_code == 409 and error_code(second) == "SHIFT_CAPACITY"
    shifts = {s["shift_id"]: s for s in api.get("crane", "/shifts").json()["shifts"]}
    assert shifts["sh-a-c1-0105-day"]["used_moves"] == 2
    third = _order(api, "cr-o3", rid, start=T3, end=T4, moves=1)
    assert third.status_code == 201, third.text
    assert third.json()["shift_used_moves"] == 3
    fourth = _order(api, "cr-o4", rid, start=T4, end="2026-01-05T05:00:00Z", moves=1)
    assert fourth.status_code == 409 and error_code(fourth) == "SHIFT_CAPACITY"


def test_overlap_rejected_on_same_crane_only(api):
    rid = ensure_booked(api, "co-1", "QSCU1000511")
    a = _order(api, "co-o1", rid, start=T1, end=T2, moves=1)
    assert a.status_code == 201, a.text
    b = _order(api, "co-o2", rid, start="2026-01-05T01:30:00Z", end="2026-01-05T02:30:00Z", moves=1)
    assert b.status_code == 409 and error_code(b) == "CRANE_OVERLAP"
    shifts = {s["shift_id"]: s for s in api.get("crane", "/shifts").json()["shifts"]}
    assert shifts["sh-a-c1-0105-day"]["used_moves"] == 1, shifts
    c = _order(api, "co-o3", rid, start=T2, end=T3, moves=1)
    assert c.status_code == 201, c.text
    d = _order(api, "co-o4", rid, crane_id="c-a-2", shift_id="sh-a-c2-0105-day",
               start="2026-01-05T01:30:00Z", end="2026-01-05T02:30:00Z", moves=1)
    assert d.status_code == 201, d.text
    assert d.json()["shift_used_moves"] == 1


def test_cancel_releases_capacity_once(api):
    rid = ensure_booked(api, "cc-1", "QSCU1000521")
    created = _order(api, "cc-o1", rid, start=T1, end=T2, moves=2)
    assert created.status_code == 201
    oid = created.json()["order_id"]
    c1 = api.post("crane", f"/crane-orders/{oid}/cancel", json={"request_id": "cc-c1"})
    assert c1.status_code == 200 and c1.json()["released"] is True, c1.text
    assert c1.json()["shift_used_moves"] == 0
    c2 = api.post("crane", f"/crane-orders/{oid}/cancel", json={"request_id": "cc-c2"})
    assert c2.status_code == 200 and c2.json()["released"] is False, c2.text
    assert c2.json()["shift_used_moves"] == 0


def test_reassign_is_atomic_across_shifts(api):
    rid = ensure_booked(api, "cra-1", "QSCU1000531")
    filler = _order(api, "cra-fill", rid, crane_id="c-a-2", shift_id="sh-a-c2-0105-day",
                    start=T1, end=T2, moves=2)
    assert filler.status_code == 201, filler.text
    moved = _order(api, "cra-o1", rid, crane_id="c-a-1", shift_id="sh-a-c1-0105-day",
                   start=T1, end=T2, moves=2)
    assert moved.status_code == 201, moved.text
    oid = moved.json()["order_id"]
    denied = api.post("crane", f"/crane-orders/{oid}/reassign", json={
        "request_id": "cra-r1", "crane_id": "c-a-2", "shift_id": "sh-a-c2-0105-day",
        "starts_at": T1, "ends_at": T2})
    assert denied.status_code == 409 and error_code(denied) == "SHIFT_CAPACITY", denied.text
    shifts = {s["shift_id"]: s for s in api.get("crane", "/shifts").json()["shifts"]}
    assert shifts["sh-a-c1-0105-day"]["used_moves"] == 2 and shifts["sh-a-c2-0105-day"]["used_moves"] == 2
    orders = {o["order_id"]: o for o in api.get("crane", "/crane-orders").json()["orders"]}
    assert orders[oid]["crane_id"] == "c-a-1" and orders[oid]["shift_id"] == "sh-a-c1-0105-day"
    ok = api.post("crane", f"/crane-orders/{oid}/reassign", json={
        "request_id": "cra-r2", "crane_id": "c-a-1", "shift_id": "sh-a-c1-0105-night",
        "starts_at": T1, "ends_at": T2})
    assert ok.status_code == 200, ok.text
    assert ok.json()["shift_id"] == "sh-a-c1-0105-night" and ok.json()["shift_used_moves"] == 2
    shifts = {s["shift_id"]: s for s in api.get("crane", "/shifts").json()["shifts"]}
    assert shifts["sh-a-c1-0105-day"]["used_moves"] == 0, shifts
    assert shifts["sh-a-c1-0105-night"]["used_moves"] == 2, shifts
    assert shifts["sh-a-c2-0105-day"]["used_moves"] == 2, shifts
