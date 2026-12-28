"""Group 3: reefer > dangerous > dry priority and preemption."""
from qhelpers import book, error_code


def test_reefer_preempts_dry_on_last_slot(api):
    assert book(api, "pr-1", "QSCU1000401", window_id="w-a-reefer-0105", cargo="dry").status_code == 201
    second = book(api, "pr-2", "QSCU1000402", window_id="w-a-reefer-0105", cargo="dry")
    assert second.status_code == 201, second.text
    dry2 = second.json()["reservation_id"]
    assert second.json()["remaining"] == 0
    reefer = book(api, "pr-3", "QSCU1000403", window_id="w-a-reefer-0105", cargo="reefer")
    assert reefer.status_code == 201, reefer.text
    assert reefer.json()["bumped"] == [dry2], reefer.json()
    assert reefer.json()["remaining"] == 0
    assert api.get("reservation", f"/reservations/{dry2}").json()["status"] == "bumped"
    quota = api.get("quota", "/quotas/w-a-reefer-0105").json()
    assert quota["remaining"] == 0 and quota["active"] == 2, quota
    cancelled = api.post("reservation", f"/reservations/{dry2}/cancel", json={"request_id": "pr-cancel-bumped"})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["released"] is False
    quota = api.get("quota", "/quotas/w-a-reefer-0105").json()
    assert quota["remaining"] == 0 and quota["active"] == 2, quota


def test_dangerous_preempts_dry_but_not_reefer(api):
    d1 = book(api, "pd-1", "QSCU1000411", window_id="w-a-danger-0105", cargo="dry")
    d2 = book(api, "pd-2", "QSCU1000412", window_id="w-a-danger-0105", cargo="dry")
    assert d1.status_code == 201 and d2.status_code == 201
    dangerous1 = book(api, "pd-3", "QSCU1000413", window_id="w-a-danger-0105", cargo="dangerous")
    assert dangerous1.status_code == 201, dangerous1.text
    assert dangerous1.json()["bumped"] == [d2.json()["reservation_id"]]
    dangerous2 = book(api, "pd-4", "QSCU1000414", window_id="w-a-danger-0105", cargo="dangerous")
    assert dangerous2.status_code == 201, dangerous2.text
    assert dangerous2.json()["bumped"] == [d1.json()["reservation_id"]]
    rejected = book(api, "pd-5", "QSCU1000415", window_id="w-a-danger-0105", cargo="dangerous")
    assert rejected.status_code == 409, rejected.text
    assert error_code(rejected) == "QUOTA_EXHAUSTED"
    reefer = book(api, "pd-6", "QSCU1000416", window_id="w-a-danger-0105", cargo="reefer")
    assert reefer.status_code == 201, reefer.text
    assert reefer.json()["bumped"] == [dangerous2.json()["reservation_id"]]
    active = api.get("reservation", "/reservations?window_id=w-a-danger-0105&status=active").json()["reservations"]
    assert sorted(r["cargo_class"] for r in active) == ["dangerous", "reefer"]
    for r in active:
        assert r["status"] == "active"


def test_quota_reconcile_and_capacity_admin(api, pg):
    assert book(api, "qr-1", "QSCU1000421", window_id="w-a-dry-0105b").status_code == 201
    assert book(api, "qr-2", "QSCU1000422", window_id="w-a-dry-0105b").status_code == 201
    below = api.post("quota", "/quotas/w-a-dry-0105b/capacity", json={"request_id": "qr-cap-1", "capacity": 1})
    assert below.status_code == 409 and error_code(below) == "CAPACITY_BELOW_ACTIVE"
    ok = api.post("quota", "/quotas/w-a-dry-0105b/capacity", json={"request_id": "qr-cap-2", "capacity": 2})
    assert ok.status_code == 200, ok.text
    assert ok.json()["remaining"] == 0 and ok.json()["active"] == 2
    with pg.cursor() as cur:
        cur.execute("UPDATE quota SET remaining = 1 WHERE window_id = 'w-a-dry-0105b'")
    drift = api.get("quota", "/quotas/w-a-dry-0105b").json()
    assert drift["remaining"] == 1 and drift["active"] == 2 and drift["capacity"] == 2, drift
    rep = api.post("quota", "/quotas/reconcile", json={"request_id": "qr-repair", "window_id": "w-a-dry-0105b"})
    assert rep.status_code == 200, rep.text
    assert rep.json()["checked"] == 1 and rep.json()["repaired"] == 1, rep.json()
    assert rep.json()["windows"][0]["before"] == 1 and rep.json()["windows"][0]["after"] == 0
    fixed = api.get("quota", "/quotas/w-a-dry-0105b").json()
    assert fixed["remaining"] == 0 and fixed["active"] == 2, fixed
