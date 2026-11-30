"""PostgreSQL 并发扫描下的检定提醒行锁去重回归测试（PP-130）。"""
from app.models.equipment import Equipment
from tests.postgresql.concurrency import post_concurrently


def test_simultaneous_calibration_scans_emit_reminder_once(pg_context):
    ctx = pg_context
    with ctx.factory() as db:
        eq = db.query(Equipment).order_by(Equipment.id).first()
        eid = eq.id

    plan_resp = ctx.client.put(
        f"/api/equipments/{eid}/calibration-plan",
        json={
            "kind": "CALIBRATION",
            "title": "模拟压力变送器周期检定",
            "interval_days": 30,
            "lead_days": 7,
            "last_completed_on": "2026-10-01",
        },
        headers=ctx.supervisor_headers,
    )
    assert plan_resp.status_code == 200

    req = ("/api/equipments/calibration-scan", {"as_of": "2026-10-25"}, ctx.supervisor_headers)
    results = post_concurrently(ctx, [req, req])
    assert [r.status_code for r in results] == [200, 200]
    counts = sorted(r.json()["data"]["emitted_count"] for r in results)
    assert counts == [0, 1]
