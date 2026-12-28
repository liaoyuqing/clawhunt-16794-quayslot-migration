"""Group 2: reschedule and cancel atomicity plus request idempotency."""
from qhelpers import book, error_code


def test_reschedule_moves_slot_atomically(api):
    created = book(api, "rs-1", "QSCU1000101", window_id="w-a-dry-0105a")
    assert created.status_code == 201, created.text
    rid = created.json()["reservation_id"]
    resp = api.post("reservation", f"/reservations/{rid}/reschedule",
                    json={"request_id": "rs-2", "window_id": "w-a-dry-0105b", "service_date": "2026-01-05"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["window_id"] == "w-a-dry-0105b" and body["previous_window_id"] == "w-a-dry-0105a"
    assert body["remaining"] == 2, body
    old_q = api.get("quota", "/quotas/w-a-dry-0105a").json()
    new_q = api.get("quota", "/quotas/w-a-dry-0105b").json()
    assert old_q["remaining"] == 2 and old_q["active"] == 0, old_q
    assert new_q["remaining"] == 2 and new_q["active"] == 1, new_q
    detail = api.get("reservation", f"/reservations/{rid}").json()
    assert detail["window_id"] == "w-a-dry-0105b" and detail["status"] == "active"


def test_failed_reschedule_keeps_old_slot(api):
    for i in range(3):
        assert book(api, f"fr-fill-{i}", f"QSCU100020{i}", window_id="w-a-dry-0105b").status_code == 201
    created = book(api, "fr-1", "QSCU1000210", window_id="w-a-dry-0105a")
    assert created.status_code == 201
    rid = created.json()["reservation_id"]
    resp = api.post("reservation", f"/reservations/{rid}/reschedule",
                    json={"request_id": "fr-2", "window_id": "w-a-dry-0105b", "service_date": "2026-01-05"})
    assert resp.status_code == 409, resp.text
    assert error_code(resp) == "QUOTA_EXHAUSTED"
    assert api.get("quota", "/quotas/w-a-dry-0105a").json()["remaining"] == 1
    assert api.get("quota", "/quotas/w-a-dry-0105a").json()["active"] == 1
    assert api.get("quota", "/quotas/w-a-dry-0105b").json()["remaining"] == 0
    detail = api.get("reservation", f"/reservations/{rid}").json()
    assert detail["window_id"] == "w-a-dry-0105a" and detail["status"] == "active"


def test_request_id_idempotency_for_create_reschedule_cancel(api):
    first = book(api, "idem-create", "QSCU1000301", window_id="w-a-dry-0105a")
    assert first.status_code == 201, first.text
    rid = first.json()["reservation_id"]
    replay = book(api, "idem-create", "QSCU1000301", window_id="w-a-dry-0105a")
    assert replay.status_code == 201, replay.text
    assert replay.json()["reservation_id"] == rid
    assert replay.json()["replayed"] is True
    assert api.get("quota", "/quotas/w-a-dry-0105a").json()["remaining"] == 1
    conflict = book(api, "idem-create", "QSCU1000399", window_id="w-a-dry-0105a")
    assert conflict.status_code == 409 and error_code(conflict) == "IDEMPOTENCY_CONFLICT"
    rs1 = api.post("reservation", f"/reservations/{rid}/reschedule",
                   json={"request_id": "idem-rs", "window_id": "w-a-dry-0105b", "service_date": "2026-01-05"})
    assert rs1.status_code == 200, rs1.text
    rs2 = api.post("reservation", f"/reservations/{rid}/reschedule",
                   json={"request_id": "idem-rs", "window_id": "w-a-dry-0105b", "service_date": "2026-01-05"})
    assert rs2.status_code == 200 and rs2.json()["replayed"] is True
    assert api.get("quota", "/quotas/w-a-dry-0105a").json()["remaining"] == 2
    assert api.get("quota", "/quotas/w-a-dry-0105b").json()["remaining"] == 2
    c1 = api.post("reservation", f"/reservations/{rid}/cancel", json={"request_id": "idem-cancel"})
    assert c1.status_code == 200 and c1.json()["released"] is True
    c2 = api.post("reservation", f"/reservations/{rid}/cancel", json={"request_id": "idem-cancel"})
    assert c2.status_code == 200 and c2.json()["replayed"] is True and c2.json()["released"] is True
    c3 = api.post("reservation", f"/reservations/{rid}/cancel", json={"request_id": "idem-cancel-2"})
    assert c3.status_code == 200 and c3.json()["released"] is False
    assert api.get("quota", "/quotas/w-a-dry-0105b").json()["remaining"] == 3
    assert api.get("quota", "/quotas/w-a-dry-0105b").json()["active"] == 0
