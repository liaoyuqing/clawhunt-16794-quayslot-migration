"""Group 9: tenant credentials and cross-tenant isolation."""
import httpx
from qhelpers import LEGACY_URL, TOKENS, book, error_code


def test_missing_or_invalid_credentials_rejected(api):
    no_headers = api.post("reservation", "/reservations", tenant=None, json={
        "request_id": "au-1", "container_no": "QSCU1001000", "cargo_class": "dry",
        "window_id": "w-a-dry-0105a", "service_date": "2026-01-05"})
    assert no_headers.status_code == 401 and error_code(no_headers) == "UNAUTHORIZED"
    wrong_token = book(api, "au-2", "QSCU1001001")
    wrong_token = api.post("reservation", "/reservations", token="wrong-token-value", json={
        "request_id": "au-3", "container_no": "QSCU1001001", "cargo_class": "dry",
        "window_id": "w-a-dry-0105a", "service_date": "2026-01-05"})
    assert wrong_token.status_code == 401 and error_code(wrong_token) == "UNAUTHORIZED"
    mismatch = api.post("reservation", "/reservations", tenant="beta", token=TOKENS["alpha"], json={
        "request_id": "au-4", "container_no": "QSCU1001002", "cargo_class": "dry",
        "window_id": "w-b-0105a", "service_date": "2026-01-05"})
    assert mismatch.status_code == 401 and error_code(mismatch) == "UNAUTHORIZED"
    for service, path in [("quota", "/quotas"), ("crane", "/shifts"), ("cutover", "/cutover/state")]:
        resp = api.get(service, path, tenant=None)
        assert resp.status_code == 401, (service, resp.text)


def test_cross_tenant_reads_and_writes_are_invisible(api):
    assert api.get("reservation", "/reservations/hist-b-001", tenant="alpha").status_code == 404
    assert api.post("reservation", "/reservations/hist-b-001/cancel", tenant="alpha",
                    json={"request_id": "au-cancel-b"}).status_code == 404
    legacy = httpx.get(LEGACY_URL + "/legacy/reservations", params={"tenant_id": "beta"}, timeout=10).json()["reservations"]
    assert any(r["reservation_id"] == "hist-b-001" and r["status"] == "active" for r in legacy)
    alpha_windows = api.get("quota", "/quotas", tenant="alpha").json()["quotas"]
    assert all(not q["window_id"].startswith("w-b-") for q in alpha_windows), [q["window_id"] for q in alpha_windows]
    assert api.get("quota", "/quotas/w-b-0105a", tenant="alpha").status_code == 404
    cross_book = book(api, "au-cross", "QSCU1001011", window_id="w-b-0105a", tenant="alpha")
    assert cross_book.status_code == 404 and error_code(cross_book) == "WINDOW_NOT_FOUND"
    beta_ok = book(api, "au-beta-1", "QSCU1001012", window_id="w-b-0105a", tenant="beta")
    assert beta_ok.status_code == 201, beta_ok.text
    beta_rid = beta_ok.json()["reservation_id"]
    assert api.get("reservation", f"/reservations/{beta_rid}", tenant="alpha").status_code == 404
    assert api.post("reservation", f"/reservations/{beta_rid}/cancel", tenant="alpha",
                    json={"request_id": "au-alpha-cancel"}).status_code == 404
    assert api.get("reservation", f"/reservations/{beta_rid}", tenant="beta").json()["status"] == "active"
    own_cancel = api.post("reservation", f"/reservations/{beta_rid}/cancel", tenant="beta",
                          json={"request_id": "au-beta-cancel"})
    assert own_cancel.status_code == 200 and own_cancel.json()["released"] is True, own_cancel.text


def test_cross_tenant_crane_and_quota_are_isolated(api):
    rid = book(api, "au-cr-1", "QSCU1001021", window_id="w-a-dry-0105b").json()["reservation_id"]
    cross_shift = api.post("crane", "/crane-orders", tenant="alpha", json={
        "request_id": "au-cr-2", "reservation_id": rid, "crane_id": "c-b-1",
        "shift_id": "sh-b-c1-0105-day", "starts_at": "2026-01-05T01:00:00Z",
        "ends_at": "2026-01-05T02:00:00Z", "moves": 1})
    assert cross_shift.status_code == 404 and error_code(cross_shift) == "SHIFT_NOT_FOUND"
    alpha_shifts = api.get("crane", "/shifts", tenant="alpha").json()["shifts"]
    assert all(not s["shift_id"].startswith("sh-b-") for s in alpha_shifts)
    cap_cross = api.post("quota", "/quotas/w-b-0105a/capacity", tenant="alpha",
                         json={"request_id": "au-cap-1", "capacity": 1})
    assert cap_cross.status_code == 404 and error_code(cap_cross) == "WINDOW_NOT_FOUND"
