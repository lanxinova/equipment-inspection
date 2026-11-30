from app.models.route import InspectionRoute
from app.models.task import InspectionTask
from tests.postgresql.concurrency import post_concurrently


def test_simultaneous_meter_observations_create_one_task(pg_context):
    ctx = pg_context
    with ctx.factory() as db:
        route = db.query(InspectionRoute).one()
        route.chemistry_rule = {"kind": "RUNTIME", "interval_hours": 24}
        rid = route.id
        db.commit()
    request = (f"/api/routes/{rid}/chemistry-observations",
               {"observed_at": "2030-10-03T00:00:00Z", "value": 24}, ctx.supervisor_headers)
    results = post_concurrently(ctx, [request, request])
    assert [r.status_code for r in results] == [200, 200]
    tids = [r.json()["data"]["task_id"] for r in results]
    assert tids[0] == tids[1] and tids[0] is not None
    with ctx.factory() as db:
        assert db.query(InspectionTask).filter(InspectionTask.trigger_snapshot.isnot(None)).count() == 1
