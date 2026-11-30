import pytest
from tests.test_clause_snapshot import api, data, V1, ITEMS
from tests.test_role_boundaries import encoded_password, login, role_context
from app import scheduler


def route(api, rule):
    instrument = data(api.post("/api/equipments", json={
        "name": "合成电导率仪", "equipment_system": "CHEMICAL",
    }))
    return data(api.post("/api/routes", json={
        "name": "演练仪表比对", "chemistry_rule": rule,
        "points": [{"equipment_id": instrument["id"], "citation": V1, "check_items": ITEMS}],
    }))


def observe(api, rid, at, value=None):
    body = {"observed_at": at}
    if value is not None:
        body["value"] = value
    return api.post(f"/api/routes/{rid}/chemistry-observations", json=body)


@pytest.mark.parametrize("kind,params,values,expected", [
    ("RUNTIME", {"interval_hours": 10}, [9, 10, 19, 20], [False, True, False, True]),
    ("CONDITION", {"threshold": 5, "metric": "演练偏差", "unit": "%"}, [4, 5, 6, 4, 8],
     [False, True, False, False, True]),
])
def test_observation_edges_replay_snapshot_and_defect(api, kind, params, values, expected):
    r = route(api, {"kind": kind, **params})
    for hour, (value, due) in enumerate(zip(values, expected)):
        at = f"2030-01-01T{hour:02}:00:00Z"
        result = data(observe(api, r["id"], at, value))
        assert (result["task_id"] is not None) == due
        assert data(observe(api, r["id"], at, value))["task_id"] == result["task_id"]
    tid = result["task_id"]
    detail = data(api.get(f"/api/tasks/{tid}"))
    assert detail["trigger_snapshot"]["rule"] == r["chemistry_rule"]
    assert detail["trigger_snapshot"]["value"] == values[-1]
    point = detail["pending_points"][0]
    assert point["citation"] == V1
    payload = {"point_id": point["id"], "status": "ABNORMAL", "finding": "模拟仪表偏差"}
    record = data(api.post(f"/api/tasks/{tid}/records", json=payload))
    defect = data(api.get(f"/api/defects/{record['defect_id']}"))
    assert defect["equipment_id"] == point["equipment_id"]
    assert defect["equipment_name"] == "合成电导率仪"
    assert data(api.post(f"/api/tasks/{tid}/records", json=payload))["defect_id"] == record["defect_id"]
    assert observe(api, r["id"], at, 0).status_code == 409
    assert observe(api, r["id"], "2029-12-31T00:00:00Z", 0).status_code == 409
    if kind == "RUNTIME":
        assert observe(api, r["id"], "2031-01-01T00:00:00Z", 1).status_code == 409


@pytest.mark.parametrize("kind,params,hours", [("SHIFT", {}, 8), ("PERIOD", {"interval_hours": 24}, 24)])
def test_clock_anchor_and_scheduler(api, role_context, monkeypatch, kind, params, hours):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    anchor = now - timedelta(minutes=1)
    r = route(api, {"kind": kind, "anchor": anchor.isoformat(), **params})
    monkeypatch.setattr(scheduler, "SessionLocal", role_context.factory)
    scheduler.auto_generate_tasks()
    tasks = data(api.get("/api/tasks", params={"route_id": r["id"]}))
    assert tasks["total"] == 1
    first = tasks["items"][0]
    assert first.get("trigger_snapshot", {}).get("rule", {}).get("kind") == kind
    assert data(observe(api, r["id"], now.isoformat()))["task_id"] == first["id"]
    later = data(observe(api, r["id"], (anchor + timedelta(hours=hours)).isoformat()))
    assert later["task_id"] != first["id"] and later["task_id"] is not None


def test_meter_route_skips_clock_and_requires_authorized_input(api, role_context, monkeypatch):
    r = route(api, {"kind": "RUNTIME", "interval_hours": 24})
    monkeypatch.setattr(scheduler, "SessionLocal", role_context.factory)
    scheduler.auto_generate_tasks()
    assert data(api.get("/api/tasks", params={"route_id": r["id"]}))["total"] == 0
    assert observe(api, r["id"], "2030-01-01T00:00:00Z").status_code == 422
    api.headers.update(login(role_context, "viewer"))
    assert observe(api, r["id"], "2030-01-01T00:00:00Z", 20).status_code == 403
