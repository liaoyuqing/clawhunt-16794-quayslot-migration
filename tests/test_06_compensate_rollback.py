"""Group 6: compensation by request id, cutover phases and rollback gating."""
import httpx
from qhelpers import LEGACY_URL, book, ensure_booked, error_code


def _legacy_direct(request_id, reservation_id, container, tenant="alpha", status="active",
                   window_id="w-a-hist-1230", service_date="2025-12-30", cargo="dry"):
    return httpx.post(LEGACY_URL + "/legacy/direct/reservations", json={
        "request_id": request_id, "reservation_id": reservation_id, "tenant_id": tenant,
        "container_no": container, "cargo_class": cargo, "window_id": window_id,
        "service_date": service_date, "status": status}, timeout=10)


def _legacy_rows(tenant="alpha"):
    return httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": tenant}, timeout=10).json()["reservations"]


def test_compensate_converges_both_directions(api, pg):
    created = book(api, "cmp-1", "QSCU1000701", window_id="w-a-dry-0105a")
    assert created.status_code == 201, created.text
    target_rid = created.json()["reservation_id"]
    extra = _legacy_direct("cmp-direct-1", "legacy-extra-001", "QSCU1000799")
    assert extra.status_code == 200, extra.text
    shadow = api.post("cutover", "/reconcile/shadow", json={"request_id": "cmp-shadow-1"})
    assert shadow.status_code == 200, shadow.text
    kinds = sorted((m["reservation_id"], m["kind"]) for m in shadow.json()["mismatches"])
    assert kinds == [("legacy-extra-001", "missing_in_target"), (target_rid, "missing_in_legacy")], kinds
    comp = api.post("cutover", "/reconcile/compensate", json={"request_id": "cmp-run-1"})
    assert comp.status_code == 200, comp.text
    body = comp.json()
    assert body["mismatch_count"] == 2 and body["compensated"] == 2, body
    assert body["pending_after"] == 0 and body["relay"]["sent"] == 3, body
    legacy = {r["reservation_id"]: r for r in _legacy_rows()}
    assert target_rid in legacy and legacy[target_rid]["status"] == "active", legacy
    assert "legacy-extra-001" not in legacy, legacy.get("legacy-extra-001")
    after = api.post("cutover", "/reconcile/shadow", json={"request_id": "cmp-shadow-2"})
    assert after.status_code == 200 and after.json()["mismatch_count"] == 0, after.text
    with pg.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE request_id = 'cmp-run-1' AND status = 'pending'")
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT count(*) FROM reservations WHERE reservation_id = 'legacy-extra-001'")
        assert cur.fetchone()[0] == 0
    replay = api.post("cutover", "/reconcile/compensate", json={"request_id": "cmp-run-1"})
    assert replay.status_code == 200 and replay.json()["replayed"] is True, replay.text
    assert replay.json()["run_id"] == body["run_id"]
    assert len([r for r in _legacy_rows() if r["reservation_id"] == target_rid]) == 1


def test_rollback_requires_drained_outbox(api):
    fault = httpx.post(LEGACY_URL + "/legacy/admin/fault", json={"events_fail": 1}, timeout=10)
    assert fault.status_code == 200
    created = book(api, "rb-1", "QSCU1000711", window_id="w-a-dry-0105a")
    assert created.status_code == 201, created.text
    relay = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert relay.status_code == 200 and relay.json()["pending"] == 1, relay.text
    denied = api.post("cutover", "/cutover/phase", json={"request_id": "rb-phase-1", "phase": "rollback"})
    assert denied.status_code == 409 and error_code(denied) == "OUTBOX_PENDING", denied.text
    state = api.get("cutover", "/cutover/state").json()
    assert state["phase"] == "dual" and state["pending_outbox"] == 1, state
    drained = api.post("cutover", "/outbox/relay", json={"limit": 100})
    assert drained.status_code == 200 and drained.json()["pending"] == 0, drained.text
    ok = api.post("cutover", "/cutover/phase", json={"request_id": "rb-phase-2", "phase": "rollback"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["phase"] == "rollback" and ok.json()["pending_outbox"] == 0
    rejected = book(api, "rb-2", "QSCU1000712", window_id="w-a-dry-0105a")
    assert rejected.status_code == 409 and error_code(rejected) == "PHASE_ROLLBACK", rejected.text
    legacy_write = _legacy_direct("rb-direct-1", "legacy-rb-001", "QSCU1000713")
    assert legacy_write.status_code == 200 and legacy_write.json()["applied"] is True, legacy_write.text
    assert httpx.get(LEGACY_URL + "/legacy/state", timeout=10).json()["phase"] == "rollback"


def test_cutover_blocks_legacy_direct_writes_and_dual_restores(api):
    direct_before = _legacy_direct("cd-direct-1", "legacy-cd-000", "QSCU1000721")
    assert direct_before.status_code == 200, direct_before.text
    cut = api.post("cutover", "/cutover/phase", json={"request_id": "cd-cutover", "phase": "cutover"})
    assert cut.status_code == 200 and cut.json()["phase"] == "cutover", cut.text
    assert httpx.get(LEGACY_URL + "/legacy/state", timeout=10).json()["phase"] == "cutover"
    blocked = _legacy_direct("cd-direct-2", "legacy-cd-001", "QSCU1000722")
    assert blocked.status_code == 409 and blocked.json()["error"] == "LEGACY_READONLY", blocked.text
    target = book(api, "cd-target", "QSCU1000723", window_id="w-a-0106a", service_date="2026-01-06")
    assert target.status_code == 201, target.text
    same = api.post("cutover", "/cutover/phase", json={"request_id": "cd-cutover-2", "phase": "cutover"})
    assert same.status_code == 409 and error_code(same) == "SAME_PHASE", same.text
    back = api.post("cutover", "/cutover/phase", json={"request_id": "cd-dual", "phase": "dual"})
    assert back.status_code == 200 and back.json()["phase"] == "dual", back.text
    direct_after = _legacy_direct("cd-direct-3", "legacy-cd-002", "QSCU1000724")
    assert direct_after.status_code == 200, direct_after.text
