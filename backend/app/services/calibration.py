"""设备周期维护与计量检定临期/到期提醒、续期闭环及重复扫描去重。"""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.orm import Session

from app.models.equipment import Equipment, EquipmentStatus

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
CodeText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]

STAGE_RANK = {"OK": 0, "DUE_SOON": 1, "OVERDUE": 2}


class CalibrationPlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["CALIBRATION", "MAINTENANCE"]
    title: ShortText
    interval_days: Annotated[int, Field(strict=True, ge=1, le=3650)]
    lead_days: Annotated[int, Field(strict=True, ge=0, le=365)]
    last_completed_on: date
    certificate_no: CodeText | None = None
    clause_ref: ShortText | None = None

    @model_validator(mode="after")
    def lead_before_interval(self):
        if self.lead_days >= self.interval_days:
            raise ValueError("临期提醒提前天数必须小于周期天数")
        return self


class CalibrationRenewalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed_on: date
    certificate_no: CodeText | None = None
    notes: NoteText | None = None


class CalibrationScanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: date | None = None


def _lock_equipment(db: Session, eid: int) -> Equipment:
    query = db.query(Equipment).filter_by(id=eid)
    query.update({Equipment.updated_at: Equipment.updated_at}, synchronize_session=False)
    eq = query.populate_existing().first()
    if eq is None:
        raise HTTPException(404, "设备不存在")
    return eq


def _compute_dates(last_completed: date, interval_days: int, lead_days: int) -> tuple[date, date]:
    due_on = last_completed + timedelta(days=interval_days)
    remind_from = due_on - timedelta(days=lead_days)
    return due_on, remind_from


def evaluate_stage(plan: dict, as_of: date) -> dict:
    due_on = date.fromisoformat(plan["due_on"])
    remind_from = date.fromisoformat(plan["remind_from"])
    days_remaining = (due_on - as_of).days
    if as_of >= due_on:
        stage = "OVERDUE"
    elif as_of >= remind_from:
        stage = "DUE_SOON"
    else:
        stage = "OK"
    return {
        "stage": stage,
        "as_of": as_of.isoformat(),
        "due_on": plan["due_on"],
        "remind_from": plan["remind_from"],
        "days_remaining": days_remaining,
        "overdue_days": max(0, -days_remaining),
    }


def configure_plan(db: Session, eid: int, payload: CalibrationPlanInput, actor: str) -> dict:
    eq = _lock_equipment(db, eid)
    if eq.status == EquipmentStatus.DECOMMISSIONED:
        raise HTTPException(409, "已退役设备不能配置周期维护或检定计划")
    due_on, remind_from = _compute_dates(
        payload.last_completed_on, payload.interval_days, payload.lead_days
    )
    prev_state = eq.calibration_state or {}
    cycle = int(prev_state.get("cycle", 0)) + 1
    history = list(prev_state.get("history", []))[-19:]
    plan_data = {
        "kind": payload.kind,
        "title": payload.title,
        "interval_days": payload.interval_days,
        "lead_days": payload.lead_days,
        "last_completed_on": payload.last_completed_on.isoformat(),
        "due_on": due_on.isoformat(),
        "remind_from": remind_from.isoformat(),
        "certificate_no": payload.certificate_no,
        "clause_ref": payload.clause_ref,
        "configured_by": actor,
    }
    state_data = {
        "cycle": cycle,
        "notified_stage": None,
        "notified_on": None,
        "notified_by": None,
        "last_renewal": None,
        "history": history,
    }
    eq.calibration_plan = plan_data
    eq.calibration_state = state_data
    return {"equipment_id": eq.id, "code": eq.code, "plan": plan_data, "state": state_data}


def renew_plan(db: Session, eid: int, payload: CalibrationRenewalInput, actor: str) -> dict:
    eq = _lock_equipment(db, eid)
    if eq.status == EquipmentStatus.DECOMMISSIONED:
        raise HTTPException(409, "已退役设备不能执行检定或维护续期")
    if not eq.calibration_plan:
        raise HTTPException(409, "设备尚未配置周期维护或检定计划")

    plan = dict(eq.calibration_plan)
    state = dict(eq.calibration_state or {"cycle": 1, "history": []})
    completed_iso = payload.completed_on.isoformat()
    last_renewal = state.get("last_renewal")
    candidate_sig = {
        "completed_on": completed_iso,
        "certificate_no": payload.certificate_no,
        "notes": payload.notes,
    }

    if last_renewal is not None and completed_iso == plan["last_completed_on"]:
        prev_sig = {
            "completed_on": last_renewal["completed_on"],
            "certificate_no": last_renewal.get("certificate_no"),
            "notes": last_renewal.get("notes"),
        }
        if prev_sig == candidate_sig:
            return {
                "equipment_id": eq.id,
                "code": eq.code,
                "replayed": True,
                "plan": plan,
                "state": state,
            }
        raise HTTPException(409, "同一完成日期的续期内容冲突，请核对证书号或备注")

    prev_completed = date.fromisoformat(plan["last_completed_on"])
    if payload.completed_on < prev_completed or (
        last_renewal is not None and payload.completed_on == prev_completed
    ):
        raise HTTPException(409, "续期完成日期不能早于上次完成日期")

    due_on, remind_from = _compute_dates(
        payload.completed_on, int(plan["interval_days"]), int(plan["lead_days"])
    )
    next_cycle = int(state.get("cycle", 1)) + 1
    renewal_entry = {
        **candidate_sig,
        "cycle": next_cycle,
        "previous_due_on": plan["due_on"],
        "next_due_on": due_on.isoformat(),
        "actor": actor,
    }
    plan.update(
        last_completed_on=completed_iso,
        due_on=due_on.isoformat(),
        remind_from=remind_from.isoformat(),
        certificate_no=payload.certificate_no or plan.get("certificate_no"),
    )
    history = list(state.get("history", []))[-19:] + [renewal_entry]
    next_state = {
        "cycle": next_cycle,
        "notified_stage": None,
        "notified_on": None,
        "notified_by": None,
        "last_renewal": renewal_entry,
        "history": history,
    }
    eq.calibration_plan = plan
    eq.calibration_state = next_state
    return {
        "equipment_id": eq.id,
        "code": eq.code,
        "replayed": False,
        "plan": plan,
        "state": next_state,
    }


def list_calibration_statuses(db: Session, as_of: date | None = None) -> list[dict]:
    moment = as_of or datetime.now(timezone.utc).date()
    rows = (
        db.query(Equipment)
        .filter(
            Equipment.calibration_plan.isnot(None),
            Equipment.status != EquipmentStatus.DECOMMISSIONED,
        )
        .order_by(Equipment.id)
        .all()
    )
    items = []
    for eq in rows:
        plan = eq.calibration_plan
        state = eq.calibration_state or {"cycle": 1}
        status_info = evaluate_stage(plan, moment)
        items.append(
            {
                "equipment_id": eq.id,
                "code": eq.code,
                "name": eq.name,
                "kind": plan["kind"],
                "title": plan["title"],
                "certificate_no": plan.get("certificate_no"),
                "clause_ref": plan.get("clause_ref"),
                "cycle": state.get("cycle", 1),
                "notified_stage": state.get("notified_stage"),
                **status_info,
            }
        )
    return items


def scan_calibration_reminders(db: Session, as_of: date | None, actor: str) -> dict:
    moment = as_of or datetime.now(timezone.utc).date()
    candidates = [
        eid
        for (eid,) in db.query(Equipment.id)
        .filter(
            Equipment.calibration_plan.isnot(None),
            Equipment.status != EquipmentStatus.DECOMMISSIONED,
        )
        .order_by(Equipment.id)
        .all()
    ]
    emitted = []
    suppressed = 0
    normal = 0
    for eid in candidates:
        eq = _lock_equipment(db, eid)
        if eq.status == EquipmentStatus.DECOMMISSIONED or not eq.calibration_plan:
            continue
        plan = eq.calibration_plan
        state = dict(eq.calibration_state or {"cycle": 1, "history": []})
        eval_info = evaluate_stage(plan, moment)
        stage = eval_info["stage"]
        if stage == "OK":
            normal += 1
            continue
        prev_stage = state.get("notified_stage") or "OK"
        cycle = int(state.get("cycle", 1))
        if STAGE_RANK[stage] <= STAGE_RANK.get(prev_stage, 0):
            suppressed += 1
            continue
        reminder_id = f"CAL-{eq.id}-C{cycle}-{stage}"
        state.update(
            notified_stage=stage,
            notified_on=moment.isoformat(),
            notified_by=actor,
            last_reminder_id=reminder_id,
        )
        eq.calibration_state = state
        emitted.append(
            {
                "reminder_id": reminder_id,
                "equipment_id": eq.id,
                "code": eq.code,
                "name": eq.name,
                "kind": plan["kind"],
                "title": plan["title"],
                "cycle": cycle,
                **eval_info,
            }
        )
    return {
        "as_of": moment.isoformat(),
        "emitted": emitted,
        "emitted_count": len(emitted),
        "suppressed_duplicates": suppressed,
        "ok_count": normal,
    }
