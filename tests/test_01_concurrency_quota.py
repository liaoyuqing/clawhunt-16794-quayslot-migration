"""Group 1: concurrent contention for the last quota slots."""
from concurrent.futures import ThreadPoolExecutor

from qhelpers import Api, book, error_code


def _parallel(fn, args_list, workers):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, args_list))


def test_last_slot_never_oversold(api):
    resp = api.post("quota", "/quotas/w-a-dry-0105a/capacity", json={"request_id": "cap-0001", "capacity": 3})
    assert resp.status_code == 200, resp.text
    assert resp.json()["remaining"] == 3
    contender = Api()
    args = [(f"race-{i}", f"QSCU10000{i:02d}") for i in range(12)]
    results = _parallel(lambda a: book(contender, a[0], a[1], window_id="w-a-dry-0105a"), args, 12)
    codes = [r.status_code for r in results]
    assert codes.count(201) == 3, codes
    assert codes.count(409) == 9, codes
    conflicts = [r for r in results if r.status_code == 409]
    assert all(error_code(r) == "QUOTA_EXHAUSTED" for r in conflicts), [error_code(r) for r in conflicts]
    quota = api.get("quota", "/quotas/w-a-dry-0105a").json()
    assert quota["capacity"] == 3 and quota["remaining"] == 0 and quota["active"] == 3, quota


def test_same_container_only_one_active_under_race(api):
    contender = Api()
    args = [(f"dup-{i}",) for i in range(6)]
    results = _parallel(lambda a: book(contender, a[0], "QSCU2000001", window_id="w-a-dry-0105b"), args, 6)
    codes = [r.status_code for r in results]
    assert codes.count(201) == 1, codes
    assert codes.count(409) == 5, codes
    conflicts = [r for r in results if r.status_code == 409]
    assert all(error_code(r) == "ACTIVE_RESERVATION_EXISTS" for r in conflicts), [error_code(r) for r in conflicts]
    quota = api.get("quota", "/quotas/w-a-dry-0105b").json()
    assert quota["remaining"] == 2 and quota["active"] == 1, quota
    rows = api.get("reservation", "/reservations?window_id=w-a-dry-0105b").json()["reservations"]
    assert len(rows) == 1


def test_concurrent_cancel_releases_once(api):
    created = book(api, "cc-create", "QSCU3000001", window_id="w-a-dry-0105b")
    assert created.status_code == 201, created.text
    rid = created.json()["reservation_id"]
    contender = Api()
    args = [(f"cc-cancel-{i}",) for i in range(5)]
    results = _parallel(lambda a: contender.post("reservation", f"/reservations/{rid}/cancel",
                                                 json={"request_id": a[0]}), args, 5)
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    released = [r.json()["released"] for r in results]
    assert released.count(True) == 1 and released.count(False) == 4, released
    quota = api.get("quota", "/quotas/w-a-dry-0105b").json()
    assert quota["remaining"] == 3 and quota["active"] == 0, quota
