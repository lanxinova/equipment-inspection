"""用合成条款验证版本更新、任务执行和历史查询。"""
import pytest

from app import scheduler
from tests.test_role_boundaries import encoded_password, login, role_context  # noqa: F401


V1 = {"document_id": "demo-fuel", "version": "v1", "clause_id": "4.1", "page": 3, "text": "示例检查甲"}
V2 = {**V1, "version": "v2", "text": "示例检查乙"}
ITEMS = [{"name": "示例甲", "type": "BOOL"}]


@pytest.fixture
def api(role_context):
    ctx = role_context
    ctx.client.headers.update(login(ctx, "admin"))
    return ctx.client


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def create_route(api):
    return data(api.post("/api/routes", json={
        "name": "示例燃料路线", "points": [{"equipment_id": 1, "check_items": ITEMS, "citation": V1}],
    }))


def generate(api, rid):
    return data(api.post("/api/tasks/generate", json={"route_id": rid, "scheduled_at": "2030-01-01T08:00:00"}))


@pytest.mark.parametrize("scheduled", [False, True])
def test_generation_pins_checks_and_provenance_after_edit_and_retirement(api, role_context, monkeypatch, scheduled):
    route = create_route(api)
    point = route["points"][0]
    assert point.get("citation") == V1
    if scheduled:
        monkeypatch.setattr(scheduler, "SessionLocal", role_context.factory)
        assert scheduler.auto_generate_tasks()["total"] >= 1
        first = data(api.get("/api/tasks", params={"route_id": route["id"]}))["items"][0]
    else:
        first = generate(api, route["id"])
    data(api.put(f"/api/routes/points/{point['id']}", json={"citation": V2, "check_items": []}))
    second = generate(api, route["id"])
    original = data(api.get(f"/api/tasks/{first['id']}"))["pending_points"][0]
    assert (original["citation"], original["check_items"]) == (V1, ITEMS)
    revised = data(api.get(f"/api/tasks/{second['id']}"))["pending_points"][0]
    assert (revised["citation"], revised["check_items"]) == (V2, [])

    data(api.delete(f"/api/routes/points/{point['id']}"))
    replacement = data(api.post(f"/api/routes/{route['id']}/points", json={
        "equipment_id": 1, "check_items": [], "citation": V2,
    }))
    assert replacement["citation"] == V2 and replacement["id"] != point["id"]
    assert [p["id"] for p in data(api.get(f"/api/routes/{route['id']}"))["points"]] == [replacement["id"]]
    record_path = f"/api/tasks/{first['id']}/records"
    assert api.post(record_path, json={"point_id": replacement["id"], "status": "NORMAL"}).status_code == 400
    payload = {"point_id": point["id"], "status": "NORMAL"}
    for _ in range(2):
        result = data(api.post(record_path, json=payload))
        assert (result["citation"], result["check_items"]) == (V1, ITEMS)
    detail = data(api.get(f"/api/tasks/{first['id']}"))
    assert detail["status"] == "COMPLETED" and detail["pending_points"] == []
    assert detail["records"][0]["citation"] == V1


def test_legacy_task_keeps_live_checks_without_claiming_historical_source(api, role_context):
    point = role_context.pid
    assert api.put(f"/api/routes/points/{point}", json={"check_items": ITEMS, "citation": V1}).status_code == 200
    detail = data(api.get(f"/api/tasks/{role_context.tid}"))
    assert detail["has_point_snapshot"] is False
    old = detail["pending_points"][0]
    assert old["check_items"] == ITEMS and old["citation"] is None
    result = data(api.post(f"/api/tasks/{role_context.tid}/records", json={"point_id": point, "status": "NORMAL"}))
    assert result["citation"] is None


@pytest.mark.parametrize("change", [{"version": " "}, {"page": 0}, {"page": True}, {"text": None}])
def test_invalid_citation_refused(api, role_context, change):
    response = api.post("/api/routes/1/points", json={
        "equipment_id": 1, "check_items": [], "citation": {**V1, **change},
    })
    assert response.status_code == 422


def test_viewer_cannot_bind_citation(api, role_context):
    api.headers.update(login(role_context, "viewer"))
    assert api.put(f"/api/routes/points/{role_context.pid}", json={"citation": V1}).status_code == 403


def test_binding_audits_version_without_copying_clause_text(api, role_context):
    from app.models.audit import AuditLog

    point = create_route(api)["points"][0]
    data(api.put(f"/api/routes/points/{point['id']}", json={"citation": V2}))
    with role_context.factory() as db:
        events = db.query(AuditLog).filter_by(action="point.citation", target_id=point["id"]).order_by(AuditLog.id).all()
        assert [e.extra["after"]["version"] for e in events] == ["v1", "v2"]
        assert events[1].extra["before"]["version"] == "v1"
        assert all(e.actor == "admin" and "text" not in e.extra["after"] for e in events)
