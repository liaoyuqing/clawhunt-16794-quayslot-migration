"""Group 10: state survives service restarts without double effects."""
import httpx
from qhelpers import LEGACY_URL, book, error_code, ensure_booked


def _outbox(pg, request_id):
    with pg.cursor() as cur:
        cur.execute("SELECT event_id, status, attempts FROM outbox WHERE request_id = %s ORDER BY id", (request_id,))
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def test_outbox_replay_survives_cutover_restart(api, pg, services):
    assert httpx.post(LEGACY_URL + "/legacy/admin/fault", json={"events_fail": 1}, timeout=10).status_code == 200
    created = book(api, "rr-1", "QSCU1001101", window_id="w-a-dry-0105a")
    assert created.status_code == 201, created.text
    rid = created.json()["reservation_id"]
    first = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert first.status_code == 200 and first.json()["pending"] == 1, first.text
    events = _outbox(pg, "rr-1")
    assert events[0]["status"] == "pending" and events[0]["attempts"] == 1, events
    services.restart("cutover")
    second = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert second.status_code == 200 and second.json()["sent"] == 1 and second.json()["pending"] == 0, second.text
    events = _outbox(pg, "rr-1")
    assert events[0]["status"] == "sent" and events[0]["attempts"] == 2, events
    legacy = httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": "alpha"}, timeout=10).json()["reservations"]
    assert len([r for r in legacy if r["reservation_id"] == rid]) == 1
    third = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert third.status_code == 200 and third.json()["processed"] == 0, third.text


def test_idempotency_and_quota_survive_reservation_restart(api, pg, services):
    first = book(api, "rr-idem", "QSCU1001111", window_id="w-a-dry-0105a")
    assert first.status_code == 201, first.text
    rid = first.json()["reservation_id"]
    services.restart("reservation")
    replay = book(api, "rr-idem", "QSCU1001111", window_id="w-a-dry-0105a")
    assert replay.status_code == 201, replay.text
    assert replay.json()["reservation_id"] == rid and replay.json()["replayed"] is True
    quota = api.get("quota", "/quotas/w-a-dry-0105a").json()
    assert quota["remaining"] == 1 and quota["active"] == 1, quota
    cancel1 = api.post("reservation", f"/reservations/{rid}/cancel", json={"request_id": "rr-cancel"})
    assert cancel1.status_code == 200 and cancel1.json()["released"] is True
    services.restart("reservation")
    cancel2 = api.post("reservation", f"/reservations/{rid}/cancel", json={"request_id": "rr-cancel"})
    assert cancel2.status_code == 200, cancel2.text
    assert cancel2.json()["replayed"] is True and cancel2.json()["released"] is True
    quota = api.get("quota", "/quotas/w-a-dry-0105a").json()
    assert quota["remaining"] == 2 and quota["active"] == 0, quota


def test_crane_usage_persists_across_restart(api, services):
    rid = ensure_booked(api, "rr-cr-1", "QSCU1001121")
    created = api.post("crane", "/crane-orders", json={
        "request_id": "rr-cr-2", "reservation_id": rid, "crane_id": "c-a-1",
        "shift_id": "sh-a-c1-0105-day", "starts_at": "2026-01-05T01:00:00Z",
        "ends_at": "2026-01-05T02:00:00Z", "moves": 2})
    assert created.status_code == 201, created.text
    services.restart("crane")
    shifts = {s["shift_id"]: s for s in api.get("crane", "/shifts").json()["shifts"]}
    assert shifts["sh-a-c1-0105-day"]["used_moves"] == 2, shifts
    too_many = api.post("crane", "/crane-orders", json={
        "request_id": "rr-cr-3", "reservation_id": rid, "crane_id": "c-a-1",
        "shift_id": "sh-a-c1-0105-day", "starts_at": "2026-01-05T02:00:00Z",
        "ends_at": "2026-01-05T03:00:00Z", "moves": 2})
    assert too_many.status_code == 409 and error_code(too_many) == "SHIFT_CAPACITY"
    fits = api.post("crane", "/crane-orders", json={
        "request_id": "rr-cr-4", "reservation_id": rid, "crane_id": "c-a-1",
        "shift_id": "sh-a-c1-0105-day", "starts_at": "2026-01-05T02:00:00Z",
        "ends_at": "2026-01-05T03:00:00Z", "moves": 1})
    assert fits.status_code == 201 and fits.json()["shift_used_moves"] == 3, fits.text
