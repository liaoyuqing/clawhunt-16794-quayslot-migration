"""Group 7: side-effect free shadow comparison between target and legacy."""
import httpx
from qhelpers import LEGACY_URL, book, ensure_booked


def _legacy_rows(tenant="alpha"):
    return httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": tenant}, timeout=10).json()["reservations"]


def test_shadow_baseline_is_clean(api):
    resp = api.post("cutover", "/reconcile/shadow", json={"request_id": "sh-base-1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["checked"] == 2 and body["mismatch_count"] == 0 and body["mismatches"] == [], body


def test_shadow_detects_field_mismatch_after_legacy_diverges(api):
    created = book(api, "sh-1", "QSCU1000801", window_id="w-a-dry-0105a")
    assert created.status_code == 201
    rid = created.json()["reservation_id"]
    relay = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert relay.status_code == 200 and relay.json()["pending"] == 0, relay.text
    assert _legacy_rows() and any(r["reservation_id"] == rid for r in _legacy_rows())
    direct = httpx.post(LEGACY_URL + "/legacy/direct/reservations", json={
        "request_id": "sh-direct-1", "reservation_id": rid, "tenant_id": "alpha",
        "container_no": "QSCU1000801", "cargo_class": "dry", "window_id": "w-a-dry-0105a",
        "service_date": "2026-01-05", "status": "cancelled"}, timeout=10)
    assert direct.status_code == 200, direct.text
    shadow = api.post("cutover", "/reconcile/shadow", json={"request_id": "sh-2"})
    assert shadow.status_code == 200, shadow.text
    mm = shadow.json()["mismatches"]
    assert len(mm) == 1, mm
    assert mm[0]["reservation_id"] == rid and mm[0]["kind"] == "field_mismatch" and mm[0]["field"] == "status", mm
    assert mm[0]["target"] == "active" and mm[0]["legacy"] == "cancelled", mm


def test_shadow_does_not_write_and_replays_same_request(api, pg):
    created = book(api, "shw-1", "QSCU1000811", window_id="w-a-dry-0105a")
    assert created.status_code == 201
    rid = created.json()["reservation_id"]
    before_legacy = _legacy_rows()
    with pg.cursor() as cur:
        cur.execute("SELECT count(*) FROM reservations")
        before_target = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM outbox")
        before_outbox = cur.fetchone()[0]
    first = api.post("cutover", "/reconcile/shadow", json={"request_id": "shw-shadow"})
    assert first.status_code == 200, first.text
    assert first.json()["mismatch_count"] == 1
    assert first.json()["mismatches"][0]["kind"] == "missing_in_legacy"
    assert _legacy_rows() == before_legacy
    with pg.cursor() as cur:
        cur.execute("SELECT count(*) FROM reservations WHERE reservation_id = %s", (rid,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT count(*) FROM outbox")
        assert cur.fetchone()[0] == before_outbox
    second = api.post("cutover", "/reconcile/shadow", json={"request_id": "shw-shadow"})
    assert second.status_code == 200 and second.json()["replayed"] is True, second.text
    assert second.json()["run_id"] == first.json()["run_id"]


def test_shadow_handles_missing_in_target(api):
    direct = httpx.post(LEGACY_URL + "/legacy/direct/reservations", json={
        "request_id": "shm-direct-1", "reservation_id": "legacy-only-777", "tenant_id": "alpha",
        "container_no": "QSCU1000821", "cargo_class": "dry", "window_id": "w-a-hist-1230",
        "service_date": "2025-12-30", "status": "active"}, timeout=10)
    assert direct.status_code == 200, direct.text
    shadow = api.post("cutover", "/reconcile/shadow", json={"request_id": "shm-shadow"})
    assert shadow.status_code == 200, shadow.text
    mm = shadow.json()["mismatches"]
    assert mm == [{"reservation_id": "legacy-only-777", "kind": "missing_in_target"}], mm
