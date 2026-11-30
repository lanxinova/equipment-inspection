"""生成任务时封存测点；早期任务保留原有路线读取方式。"""
from copy import deepcopy

from sqlalchemy.orm import Session, joinedload

from app.models.route import InspectionPoint, InspectionRoute
from app.models.task import InspectionTask


def point_definition(point: InspectionPoint, *, include_citation: bool) -> dict:
    return {
        "id": point.id, "point_no": point.point_no, "sequence": point.sequence,
        "check_items": deepcopy(point.check_items), "standard": point.standard,
        "citation": deepcopy(point.citation) if include_citation else None,
        "equipment_id": point.equipment_id,
        "equipment_name": point.equipment.name if point.equipment else None,
        "equipment_code": point.equipment.code if point.equipment else None,
    }


def snapshot_points(route: InspectionRoute) -> list[dict]:
    return [point_definition(p, include_citation=True) for p in route.points]


def task_points(db: Session, task: InspectionTask) -> list[dict]:
    if task.point_snapshot is not None:
        return task.point_snapshot
    points = (db.query(InspectionPoint)
              .options(joinedload(InspectionPoint.equipment))
              .filter_by(route_id=task.route_id, retired_at=None)
              .order_by(InspectionPoint.sequence, InspectionPoint.id)
              .all())
    return [point_definition(p, include_citation=False) for p in points]
