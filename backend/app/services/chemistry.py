"""离线时钟和人工观测触发点检；路线锁保护水位及任务的原子更新。"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.route import InspectionRoute
from app.models.task import InspectionTask
from app.services.inspection_points import snapshot_points


def evaluate_trigger(db: Session, rid: int, observed_at: datetime, value: float | None, actor: str) -> tuple[int | None, bool]:
    query = db.query(InspectionRoute).filter_by(id=rid)
    query.update({InspectionRoute.updated_at: InspectionRoute.updated_at}, synchronize_session=False)
    route = query.populate_existing().first()
    if route is None:
        raise HTTPException(404, "路线不存在")
    if not route.is_active or not route.chemistry_rule:
        raise HTTPException(409, "需要启用的化学定期工作路线")

    rule = route.chemistry_rule
    kind = rule["kind"]
    moment = observed_at.astimezone(timezone.utc)
    state = route.chemistry_state or {}
    at = moment.isoformat()
    due_at = moment
    if kind in ("SHIFT", "PERIOD"):
        if value is not None:
            raise HTTPException(422, "时钟触发无需读数")
        anchor = datetime.fromisoformat(rule["anchor"])
        if moment < anchor:
            return None, False
        interval = timedelta(hours=8 if kind == "SHIFT" else rule["interval_hours"])
        slot = (moment - anchor) // interval
        if slot <= state.get("slot", -1):
            return (state["task_id"] if slot == state["slot"] else None), False
        due = True
        due_at = anchor.astimezone(timezone.utc) + slot * interval
        next_state = {"slot": slot}
    else:
        if value is None or (kind == "RUNTIME" and value < 0):
            raise HTTPException(422, "需提供有效读数；运行小时必须非负")
        if state:
            previous = datetime.fromisoformat(state["at"])
            if moment == previous and value == state["value"]:
                return state["task_id"], False
            if moment <= previous:
                raise HTTPException(409, "观测时间冲突或早于最近观测")
        if kind == "RUNTIME":
            previous_value = state.get("value", 0)
            if value < previous_value:
                raise HTTPException(409, "累计运行小时不能倒退")
            due = value // rule["interval_hours"] > previous_value // rule["interval_hours"]
        else:
            due = value >= rule["threshold"] and (not state or state["value"] < rule["threshold"])
        next_state = {"at": at, "value": value}

    task_id = None
    if due:
        points = snapshot_points(route)
        if not points:
            raise HTTPException(409, "化学定期工作需至少一个有效测点")
        task = InspectionTask(
            task_no=f"CH-{uuid4().hex}", route_id=rid, scheduled_at=due_at.replace(tzinfo=None),
            point_snapshot=points,
            trigger_snapshot={"rule": rule, "observed_at": at, "value": value, "actor": actor},
        )
        db.add(task)
        db.flush()
        task_id = task.id
    route.chemistry_state = {**next_state, "task_id": task_id}
    return task_id, due
