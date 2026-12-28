"""Group 5: transactional outbox, relay retries and legacy idempotency."""
from qhelpers import LEGACY_URL, book, error_code
import httpx


def _outbox(pg, request_id):
    with pg.cursor() as cur:
        cur.execute("SELECT event_id, op, payload, status, attempts FROM outbox WHERE request_id = %s ORDER BY id", (request_id,))
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def test_outbox_written_in_same_transaction(api, pg):
    created = book(api, "ob-1", "QSCU1000601", window_id="w-a-dry-0105a")
    assert created.status_code == 201, created.text
    rid = created.json()["reservation_id"]
    events = _outbox(pg, "ob-1")
    assert len(events) == 1, events
    assert events[0]["op"] == "reservation_upsert" and events[0]["status"] == "pending"
    assert events[0]["payload"]["reservation_id"] == rid and events[0]["payload"]["status"] == "active"
    dup = book(api, "ob-2", "QSCU1000601", window_id="w-a-dry-0105a")
    assert dup.status_code == 409 and error_code(dup) == "ACTIVE_RESERVATION_EXISTS"
    assert _outbox(pg, "ob-2") == []
    assert _outbox(pg, "ob-1") and len(_outbox(pg, "ob-1")) == 1


def test_relay_delivers_and_legacy_is_idempotent(api, pg):
    created = book(api, "or-1", "QSCU1000611", window_id="w-a-dry-0105a")
    assert created.status_code == 201
    relay = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert relay.status_code == 200, relay.text
    assert relay.json()["sent"] == 1 and relay.json()["failed"] == 0 and relay.json()["pending"] == 0, relay.json()
    events = _outbox(pg, "or-1")
    assert events[0]["status"] == "sent" and events[0]["attempts"] == 1
    legacy = httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": "alpha"}, timeout=10).json()["reservations"]
    found = [r for r in legacy if r["reservation_id"] == created.json()["reservation_id"]]
    assert len(found) == 1, legacy
    assert found[0]["container_no"] == "QSCU1000611" and found[0]["status"] == "active"
    replay = httpx.post(LEGACY_URL + "/legacy/events", json={
        "event_id": events[0]["event_id"], "request_id": "or-1", "op": events[0]["op"],
        "payload": events[0]["payload"]}, timeout=10)
    assert replay.status_code == 200 and replay.json()["duplicate"] is True, replay.text
    second_relay = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert second_relay.status_code == 200 and second_relay.json()["processed"] == 0, second_relay.text
    legacy = httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": "alpha"}, timeout=10).json()["reservations"]
    assert len(legacy) == 3, legacy


def test_failed_legacy_keeps_event_pending_then_retry(api, pg):
    fault = httpx.post(LEGACY_URL + "/legacy/admin/fault", json={"events_fail": 1}, timeout=10)
    assert fault.status_code == 200 and fault.json()["fault_remaining"] == 1
    created = book(api, "of-1", "QSCU1000621", window_id="w-a-dry-0105a")
    assert created.status_code == 201
    rid = created.json()["reservation_id"]
    first = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert first.status_code == 200, first.text
    assert first.json()["sent"] == 0 and first.json()["failed"] == 1 and first.json()["pending"] == 1, first.json()
    events = _outbox(pg, "of-1")
    assert events[0]["status"] == "pending" and events[0]["attempts"] == 1, events
    legacy = httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": "alpha"}, timeout=10).json()["reservations"]
    assert all(r["reservation_id"] != rid for r in legacy)
    second = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert second.status_code == 200 and second.json()["sent"] == 1 and second.json()["pending"] == 0, second.text
    events = _outbox(pg, "of-1")
    assert events[0]["status"] == "sent" and events[0]["attempts"] == 2, events
    legacy = httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": "alpha"}, timeout=10).json()["reservations"]
    found = [r for r in legacy if r["reservation_id"] == rid]
    assert len(found) == 1 and found[0]["status"] == "active"
    assert httpx.get(LEGACY_URL + "/legacy/state", timeout=10).json()["fault_remaining"] == 0
