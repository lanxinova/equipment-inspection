"""预测性维护：基于近 90 天点检/缺陷数据 + 健康度，估算设备风险

算法（简化版，不是真 ML）：
- defects_90d 权重 0.30：每条缺陷 +10 风险（封顶 50）
- critical_90d 权重 0.25：每条 CRITICAL +20（封顶 60）
- abnormal_records_90d 权重 0.15：每条异常测点 +5（封顶 30）
- (100 - health_score) 权重 0.20：直接折算
- criticality 加成：A 级 +15、B 级 +5、C 级 +0
- 状态加成：MAINTENANCE +10
risk_score = 限制在 [0, 100]
failure_probability ≈ risk_score / 100 但用 sigmoid 平滑

输出 Top N（按 risk_score 倒序），并给出推荐建议。
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.models.equipment import Equipment, Criticality, EquipmentStatus
from app.models.defect import Defect, DefectSeverity, DefectStatus
from app.models.task import InspectionRecord, PointStatus
from app.models.route import InspectionPoint
from app.models.user import User
from app.services.risk_calibration import (
    BacktestRequest,
    CalibrationRequest,
    compute_heuristic_risk_score,
    heuristic_sigmoid_probability,
    run_calibration_evaluation,
    utc_iso,
)
from app.utils.helpers import api_response

router = APIRouter(prefix="/api/predictive", tags=["预测性维护"])


def _criticality_bonus(c: Criticality) -> int:
    if c == Criticality.A:
        return 15
    if c == Criticality.B:
        return 5
    return 0


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _level(risk_score: float) -> str:
    if risk_score >= 65:
        return "HIGH"
    if risk_score >= 40:
        return "MEDIUM"
    return "LOW"


def _recommend(eq: Equipment, defects_90d: int, critical_90d: int, abnormal_90d: int, risk_score: float) -> str:
    if risk_score >= 80:
        return "建议立即停机检查，优先处置；安排专项检修"
    if risk_score >= 65:
        if critical_90d:
            return "近期出现紧急缺陷，建议 7 日内安排深度检修，加密点检频次"
        return "高风险，建议安排 30 日内检修 + 每日加密点检"
    if risk_score >= 40:
        if defects_90d >= 3:
            return "中等风险，近 90 天缺陷较多，建议复盘根因 + 适度增加润滑/清洁频次"
        return "中等风险，关注重点测点参数趋势"
    if abnormal_90d >= 3:
        return "整体正常，但点检异常偏多，建议核查测点判据是否合理"
    return "运行良好，按现有计划维护"


@router.get("/ranking")
def predictive_ranking(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    since = datetime.utcnow() - timedelta(days=90)

    # 全量设备
    equipments: List[Equipment] = db.query(Equipment).filter(
        Equipment.status != EquipmentStatus.DECOMMISSIONED
    ).all()

    # 缺陷总数（按设备 group）
    defect_rows = (
        db.query(Defect.equipment_id, func.count(Defect.id))
        .filter(Defect.created_at >= since)
        .group_by(Defect.equipment_id)
        .all()
    )
    defect_map = {r[0]: r[1] for r in defect_rows}
    # CRITICAL 单独统计
    critical_rows = (
        db.query(Defect.equipment_id, func.count(Defect.id))
        .filter(Defect.created_at >= since, Defect.severity == DefectSeverity.CRITICAL)
        .group_by(Defect.equipment_id)
        .all()
    )
    critical_map = {r[0]: r[1] for r in critical_rows}

    # 点检异常记录数：通过 InspectionPoint 反查 equipment
    abnormal_rows = (
        db.query(InspectionPoint.equipment_id, func.count(InspectionRecord.id))
        .join(InspectionRecord, InspectionRecord.point_id == InspectionPoint.id)
        .filter(
            InspectionRecord.recorded_at >= since,
            InspectionRecord.status.in_([PointStatus.ABNORMAL, PointStatus.SEVERE]),
        )
        .group_by(InspectionPoint.equipment_id)
        .all()
    )
    abnormal_map = {r[0]: r[1] for r in abnormal_rows}

    items = []
    for eq in equipments:
        defects_90d = defect_map.get(eq.id, 0)
        critical_90d = critical_map.get(eq.id, 0)
        abnormal_90d = abnormal_map.get(eq.id, 0)
        health = eq.health_score if eq.health_score is not None else 100

        risk_score = compute_heuristic_risk_score(
            defects_count=defects_90d,
            critical_count=critical_90d,
            abnormal_count=abnormal_90d,
            health_score=health,
            criticality=eq.criticality.value if hasattr(eq.criticality, "value") else str(eq.criticality),
            status=eq.status.value if hasattr(eq.status, "value") else str(eq.status),
        )
        # 未经标签校准的启发式平滑值，显式标明口径与未校准边界
        prob = heuristic_sigmoid_probability(risk_score)

        items.append({
            "equipment_id": eq.id,
            "code": eq.code,
            "name": eq.name,
            "equipment_system": eq.equipment_system.value if hasattr(eq.equipment_system, "value") else eq.equipment_system,
            "criticality": eq.criticality.value if hasattr(eq.criticality, "value") else eq.criticality,
            "status": eq.status.value if hasattr(eq.status, "value") else eq.status,
            "health_score": health,
            "defects_90d": defects_90d,
            "critical_90d": critical_90d,
            "abnormal_records_90d": abnormal_90d,
            "failure_probability": round(prob, 3),
            "probability_mode": "HEURISTIC_UNCALIBRATED",
            "is_calibrated_probability": False,
            "target_failure_mode": "MAJOR_OR_CRITICAL_DEFECT",
            "horizon_days": 30,
            "risk_score": round(risk_score, 1),
            "risk_level": _level(risk_score),
            "recommendation": _recommend(eq, defects_90d, critical_90d, abnormal_90d, risk_score),
        })

    items.sort(key=lambda x: x["risk_score"], reverse=True)
    return api_response(data=items[:limit])


@router.post("/calibrate")
def calibrate_risk_model(
    payload: CalibrationRequest,
    _: User = Depends(get_current_user),
):
    """基于带时间标签的历史风险快照执行时间留出评估、基线对比与 Platt 概率校准。"""
    normalized = [
        {
            "equipment_code": s.equipment_code,
            "as_of_utc": utc_iso(s.as_of),
            "risk_score": float(s.risk_score),
            "label": 1 if s.outcome_occurred else 0,
        }
        for s in payload.samples
    ]
    report = run_calibration_evaluation(
        normalized,
        failure_type=payload.failure_type,
        horizon_days=payload.horizon_days,
        lookback_days=payload.lookback_days,
        top_k_ratio=payload.top_k_ratio,
    )
    return api_response(data=report)


@router.post("/backtest")
def backtest_from_database_history(
    payload: BacktestRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """零时间泄漏历史回测：严格按截止时点分别提取过去窗口特征与未来窗口故障标签并评估校准。"""
    equipments: List[Equipment] = db.query(Equipment).filter(
        Equipment.status != EquipmentStatus.DECOMMISSIONED
    ).all()
    if not equipments:
        report = run_calibration_evaluation(
            [],
            failure_type=payload.failure_type,
            horizon_days=payload.horizon_days,
            lookback_days=payload.lookback_days,
            top_k_ratio=payload.top_k_ratio,
        )
        return api_response(data=report)

    defects = db.query(Defect).filter(Defect.status != DefectStatus.CANCELLED).all()
    records = (
        db.query(InspectionPoint.equipment_id, InspectionRecord.recorded_at, InspectionRecord.status)
        .join(InspectionRecord, InspectionRecord.point_id == InspectionPoint.id)
        .filter(InspectionRecord.status.in_([PointStatus.ABNORMAL, PointStatus.SEVERE]))
        .all()
    )

    def _naive_utc(dt: datetime) -> datetime:
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo is not None else dt

    defects_by_eq: dict[int, list[tuple[datetime, DefectSeverity]]] = {}
    for d in defects:
        ts = _naive_utc(d.reported_at or d.created_at)
        defects_by_eq.setdefault(d.equipment_id, []).append((ts, d.severity))

    records_by_eq: dict[int, list[tuple[datetime, PointStatus]]] = {}
    for eq_id, rec_at, st in records:
        if rec_at is not None:
            records_by_eq.setdefault(eq_id, []).append((_naive_utc(rec_at), st))

    samples = []
    for cutoff in sorted(payload.cutoff_dates):
        as_of_naive = _naive_utc(cutoff)
        feat_start = as_of_naive - timedelta(days=payload.lookback_days)
        label_end = as_of_naive + timedelta(days=payload.horizon_days)

        for eq in equipments:
            eq_defects = defects_by_eq.get(eq.id, [])
            eq_records = records_by_eq.get(eq.id, [])

            # 特征严格限定在 [as_of - lookback_days, as_of]，杜绝未来信息泄漏
            past_defects = [sev for ts, sev in eq_defects if feat_start <= ts <= as_of_naive]
            past_critical = sum(1 for sev in past_defects if sev == DefectSeverity.CRITICAL)
            past_abnormal = sum(1 for ts, _ in eq_records if feat_start <= ts <= as_of_naive)

            score = compute_heuristic_risk_score(
                defects_count=len(past_defects),
                critical_count=past_critical,
                abnormal_count=past_abnormal,
                health_score=eq.health_score if eq.health_score is not None else 100,
                criticality=eq.criticality.value if hasattr(eq.criticality, "value") else str(eq.criticality),
                status=eq.status.value if hasattr(eq.status, "value") else str(eq.status),
            )

            # 标签严格限定在未来预测窗口 (as_of, as_of + horizon_days]
            if payload.failure_type == "MAJOR_OR_CRITICAL_DEFECT":
                occurred = any(
                    as_of_naive < ts <= label_end and sev in (DefectSeverity.MAJOR, DefectSeverity.CRITICAL)
                    for ts, sev in eq_defects
                )
            elif payload.failure_type == "CRITICAL_DEFECT_ONLY":
                occurred = any(
                    as_of_naive < ts <= label_end and sev == DefectSeverity.CRITICAL
                    for ts, sev in eq_defects
                )
            else:
                occurred = any(
                    as_of_naive < ts <= label_end and st == PointStatus.SEVERE
                    for ts, st in eq_records
                )

            samples.append(
                {
                    "equipment_code": eq.code,
                    "as_of_utc": utc_iso(cutoff),
                    "risk_score": round(score, 2),
                    "label": 1 if occurred else 0,
                }
            )

    report = run_calibration_evaluation(
        samples,
        failure_type=payload.failure_type,
        horizon_days=payload.horizon_days,
        lookback_days=payload.lookback_days,
        top_k_ratio=payload.top_k_ratio,
    )
    report["cutoff_count"] = len(payload.cutoff_dates)
    report["equipment_count"] = len(equipments)
    return api_response(data=report)
