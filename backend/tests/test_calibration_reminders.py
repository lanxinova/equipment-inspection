"""设备周期维护与计量检定临期、到期、续期及重复扫描去重测试（PP-130）。"""
import pytest
from app import scheduler
from tests.test_clause_snapshot import api, data  # noqa: F401
from tests.test_role_boundaries import encoded_password, login, role_context  # noqa: F401


@pytest.mark.parametrize("kind,title", [
    ("CALIBRATION", "模拟电子皮带秤周期检定"),
    ("MAINTENANCE", "模拟给水泵周期切换维护"),
])
def test_lifecycle_due_soon_overdue_dedup_and_renewal(api, kind, title):
    eq = data(api.post("/api/equipments", json={
        "name": "模拟计量与辅机设备",
        "equipment_system": "AUXILIARY",
    }))
    eid = eq["id"]

    # lead_days >= interval_days 必须拒绝
    bad = api.put(f"/api/equipments/{eid}/calibration-plan", json={
        "kind": kind,
        "title": title,
        "interval_days": 30,
        "lead_days": 30,
        "last_completed_on": "2026-10-01",
    })
    assert bad.status_code == 422

    # 正常配置：2026-10-01 完成，周期 30 天 -> due_on = 2026-10-31，lead_days = 7 -> remind_from = 2026-10-24
    configured = data(api.put(f"/api/equipments/{eid}/calibration-plan", json={
        "kind": kind,
        "title": title,
        "interval_days": 30,
        "lead_days": 7,
        "last_completed_on": "2026-10-01",
        "certificate_no": "CERT-2026-001",
        "clause_ref": "模拟计量规程-4.2",
    }))
    assert configured["plan"]["due_on"] == "2026-10-31"
    assert configured["plan"]["remind_from"] == "2026-10-24"
    assert configured["state"]["cycle"] == 1

    # 1) 临期前（2026-10-23）：状态 OK，扫描不触发提醒
    s0 = data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-10-23"}))
    assert s0["emitted_count"] == 0 and s0["ok_count"] == 1

    # 2) 进入临期窗口首日（2026-10-24）：触发 1 条 DUE_SOON 提醒；同日或临期内再次运行自动去重
    s1 = data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-10-24"}))
    assert s1["emitted_count"] == 1
    assert s1["emitted"][0]["stage"] == "DUE_SOON"
    assert s1["emitted"][0]["reminder_id"] == f"CAL-{eid}-C1-DUE_SOON"

    s1_dup = data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-10-28"}))
    assert s1_dup["emitted_count"] == 0 and s1_dup["suppressed_duplicates"] == 1

    # 3) 到达/超过检定到期日（2026-10-31）：升级发送 1 条 OVERDUE 提醒；之后重复扫描不再重发
    s2 = data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-10-31"}))
    assert s2["emitted_count"] == 1
    assert s2["emitted"][0]["stage"] == "OVERDUE"
    assert s2["emitted"][0]["reminder_id"] == f"CAL-{eid}-C1-OVERDUE"

    s2_dup = data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-11-05"}))
    assert s2_dup["emitted_count"] == 0 and s2_dup["suppressed_duplicates"] == 1

    # 4) 续期边界：早于上次完成日拒绝；正常续期推进至 cycle=2 并重置提醒去重状态
    assert api.post(f"/api/equipments/{eid}/calibration-renewals", json={
        "completed_on": "2026-09-30",
    }).status_code == 409

    renew_body = {
        "completed_on": "2026-11-05",
        "certificate_no": "CERT-2026-002",
        "notes": "模拟实验室周期复检合格",
    }
    renewed = data(api.post(f"/api/equipments/{eid}/calibration-renewals", json=renew_body))
    assert renewed["replayed"] is False
    assert renewed["state"]["cycle"] == 2
    assert renewed["plan"]["due_on"] == "2026-12-05"
    assert renewed["plan"]["remind_from"] == "2026-11-28"

    # 相同续期请求幂等重放；同完成日篡改证书号返回 409
    replayed = data(api.post(f"/api/equipments/{eid}/calibration-renewals", json=renew_body))
    assert replayed["replayed"] is True and replayed["state"]["cycle"] == 2
    assert api.post(f"/api/equipments/{eid}/calibration-renewals", json={
        **renew_body, "certificate_no": "TAMPERED-999",
    }).status_code == 409

    # 5) 续期后下一周期：2026-11-10 为 OK，到 2026-11-28 正常产生 C2 的新临期提醒
    assert data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-11-10"}))["ok_count"] == 1
    next_due = data(api.post("/api/equipments/calibration-scan", json={"as_of": "2026-11-28"}))
    assert next_due["emitted_count"] == 1
    assert next_due["emitted"][0]["reminder_id"] == f"CAL-{eid}-C2-DUE_SOON"


def test_scheduler_job_decommissioned_skip_and_role_boundary(api, role_context, monkeypatch):
    from datetime import datetime, timedelta, timezone

    eq = data(api.post("/api/equipments", json={
        "name": "模拟在线硅表",
        "equipment_system": "CHEMICAL",
    }))
    eid = eq["id"]
    # 配置已经处于临期的计划，使 scheduler 按今日 UTC 扫描可命中一次且重复触发去重
    completed = (datetime.now(timezone.utc).date() - timedelta(days=26)).isoformat()
    api.put(f"/api/equipments/{eid}/calibration-plan", json={
        "kind": "CALIBRATION",
        "title": "模拟硅表校准",
        "interval_days": 30,
        "lead_days": 7,
        "last_completed_on": completed,
    })

    monkeypatch.setattr(scheduler, "SessionLocal", role_context.factory)
    first = scheduler.trigger("sweep_calibration_reminders")["result"]
    second = scheduler.trigger("sweep_calibration_reminders")["result"]
    assert first["emitted_count"] == 1
    assert second["emitted_count"] == 0 and second["suppressed_duplicates"] == 1

    # 退役设备不再参与状态统计与新计划配置
    api.put(f"/api/equipments/{eid}", json={"status": "DECOMMISSIONED"})
    listing = data(api.get("/api/equipments/calibration-status"))
    assert listing["total"] == 0
    assert api.put(f"/api/equipments/{eid}/calibration-plan", json={
        "kind": "CALIBRATION",
        "title": "模拟硅表校准",
        "interval_days": 30,
        "lead_days": 7,
        "last_completed_on": completed,
    }).status_code == 409

    # 只读角色可查状态但不可执行写操作或扫描写库
    api.headers.update(login(role_context, "viewer"))
    assert api.get("/api/equipments/calibration-status").status_code == 200
    assert api.post("/api/equipments/calibration-scan", json={}).status_code == 403
