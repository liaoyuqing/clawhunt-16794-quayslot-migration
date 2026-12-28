"""Group 8: booking cutoff, service-date checks and cross-midnight windows."""
from qhelpers import book, error_code


def test_cutoff_boundary_is_rejected_and_earlier_is_accepted(api):
    boundary = book(api, "co-b1", "QSCU1000901", window_id="w-a-boundary", service_date="2026-01-04")
    assert boundary.status_code == 409 and error_code(boundary) == "CUTOFF_PASSED", boundary.text
    closed = book(api, "co-c1", "QSCU1000902", window_id="w-a-closed", service_date="2026-01-04")
    assert closed.status_code == 409 and error_code(closed) == "CUTOFF_PASSED", closed.text
    open_ok = book(api, "co-o1", "QSCU1000903", window_id="w-a-dry-0105a", service_date="2026-01-05")
    assert open_ok.status_code == 201, open_ok.text
    assert api.get("quota", "/quotas/w-a-boundary").json()["remaining"] == 2


def test_cross_midnight_window_belongs_to_start_service_date(api, pg):
    with pg.cursor() as cur:
        cur.execute("SELECT service_date::text, window_start, window_end FROM windows WHERE window_id = 'w-a-cross-0105'")
        sd, ws, we = cur.fetchone()
    assert sd == "2026-01-05"
    assert ws.astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") == "2026-01-05T15:00:00Z"
    assert we.astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") == "2026-01-05T19:00:00Z"
    ok = book(api, "cm-1", "QSCU1000911", window_id="w-a-cross-0105", service_date="2026-01-05")
    assert ok.status_code == 201, ok.text
    rid = ok.json()["reservation_id"]
    detail = api.get("reservation", f"/reservations/{rid}").json()
    assert detail["service_date"] == "2026-01-05" and detail["status"] == "active"
    wrong = book(api, "cm-2", "QSCU1000912", window_id="w-a-cross-0105", service_date="2026-01-06")
    assert wrong.status_code == 409 and error_code(wrong) == "SERVICE_DATE_MISMATCH", wrong.text
    nextday_wrong = book(api, "cm-3", "QSCU1000913", window_id="w-a-0106a", service_date="2026-01-07")
    assert nextday_wrong.status_code == 409 and error_code(nextday_wrong) == "SERVICE_DATE_MISMATCH"
    nextday_ok = book(api, "cm-4", "QSCU1000914", window_id="w-a-0106a", service_date="2026-01-06")
    assert nextday_ok.status_code == 201, nextday_ok.text


def test_invalid_input_and_unknown_window(api):
    bad_class = book(api, "iv-1", "QSCU1000921", cargo="liquid")
    assert bad_class.status_code == 400 and error_code(bad_class) == "INVALID_CARGO_CLASS"
    bad_window = book(api, "iv-2", "QSCU1000922", window_id="w-a-missing")
    assert bad_window.status_code == 404 and error_code(bad_window) == "WINDOW_NOT_FOUND"
    missing = api.post("reservation", "/reservations", json={"request_id": "iv-3", "container_no": "QSCU1000923"})
    assert missing.status_code == 400 and error_code(missing) == "MISSING_FIELD"
