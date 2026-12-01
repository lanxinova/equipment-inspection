"""设备故障风险预测校准：显式故障类型、预测窗口、时间留出基线对比与 Platt 概率校准。"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator

FailureType = Literal[
    "MAJOR_OR_CRITICAL_DEFECT",
    "CRITICAL_DEFECT_ONLY",
    "ABNORMAL_INSPECTION_BURST",
]

FAILURE_TYPE_DEFINITIONS: dict[str, str] = {
    "MAJOR_OR_CRITICAL_DEFECT": "预测窗口 (as_of, as_of + horizon_days] 内发生至少 1 条未取消的 MAJOR 或 CRITICAL 缺陷",
    "CRITICAL_DEFECT_ONLY": "预测窗口 (as_of, as_of + horizon_days] 内发生至少 1 条未取消的 CRITICAL 紧急缺陷",
    "ABNORMAL_INSPECTION_BURST": "预测窗口 (as_of, as_of + horizon_days] 内发生至少 1 条 SEVERE 点检异常记录",
}

MIN_TOTAL_SAMPLES = 20
MIN_CLASS_COUNT_TRAIN = 3
MIN_CLASS_COUNT_HOLDOUT = 2
MAX_VALIDATED_ECE = 0.15


def sigmoid(z: float) -> float:
    clamped = max(-35.0, min(35.0, z))
    return 1.0 / (1.0 + math.exp(-clamped))


def heuristic_sigmoid_probability(risk_score: float) -> float:
    """既有未校准启发式映射，作为基线对比参照，不作为经校准故障概率。"""
    return sigmoid((risk_score - 50.0) / 12.0)


def compute_heuristic_risk_score(
    *,
    defects_count: int,
    critical_count: int,
    abnormal_count: int,
    health_score: float,
    criticality: str,
    status: str,
) -> float:
    base = (
        min(defects_count * 10, 50) * 0.30
        + min(critical_count * 20, 60) * 0.25
        + min(abnormal_count * 5, 30) * 0.15
        + (100.0 - float(health_score)) * 0.20
    )
    if criticality == "A":
        base += 15.0
    elif criticality == "B":
        base += 5.0
    if status == "MAINTENANCE":
        base += 10.0
    return max(0.0, min(100.0, base))


class LabeledRiskSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    equipment_code: Annotated[str, Field(min_length=1, max_length=50, pattern=r"\S")]
    as_of: AwareDatetime
    risk_score: Annotated[float, Field(ge=0.0, le=100.0, allow_inf_nan=False)]
    outcome_occurred: StrictBool

    @field_validator("risk_score", mode="before")
    @classmethod
    def reject_bool_score(cls, value):
        if isinstance(value, bool):
            raise ValueError("risk_score 不能为布尔值")
        return value


class CalibrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    failure_type: FailureType = "MAJOR_OR_CRITICAL_DEFECT"
    horizon_days: Annotated[int, Field(strict=True, ge=7, le=90)] = 30
    lookback_days: Annotated[int, Field(strict=True, ge=30, le=180)] = 90
    top_k_ratio: Annotated[float, Field(ge=0.1, le=0.5, allow_inf_nan=False)] = 0.25
    samples: Annotated[list[LabeledRiskSample], Field(min_length=1, max_length=5000)]


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    failure_type: FailureType = "MAJOR_OR_CRITICAL_DEFECT"
    horizon_days: Annotated[int, Field(strict=True, ge=7, le=90)] = 30
    lookback_days: Annotated[int, Field(strict=True, ge=30, le=180)] = 90
    top_k_ratio: Annotated[float, Field(ge=0.1, le=0.5, allow_inf_nan=False)] = 0.25
    cutoff_dates: Annotated[list[AwareDatetime], Field(min_length=2, max_length=36)]


def fit_platt_calibration(scores: list[float], labels: list[int], *, l2: float = 0.01) -> tuple[float, float]:
    """L2 正则化逻辑回归（Platt scaling）：p = sigmoid(a * (score/100) + b)。"""
    xs = [s / 100.0 for s in scores]
    ys = [float(y) for y in labels]
    pos = sum(ys)
    neg = len(ys) - pos
    a = 0.0
    b = math.log((pos + 0.5) / (neg + 0.5))

    for _ in range(60):
        g_a = l2 * a
        g_b = l2 * b
        h_aa = l2
        h_ab = 0.0
        h_bb = l2
        for x, y in zip(xs, ys):
            p = sigmoid(a * x + b)
            w = max(p * (1.0 - p), 1e-9)
            diff = p - y
            g_a += diff * x
            g_b += diff
            h_aa += w * x * x
            h_ab += w * x
            h_bb += w
        det = h_aa * h_bb - h_ab * h_ab
        if abs(det) < 1e-12:
            break
        step_a = (h_bb * g_a - h_ab * g_b) / det
        step_b = (-h_ab * g_a + h_aa * g_b) / det
        a -= step_a
        b -= step_b
        if abs(step_a) < 1e-7 and abs(step_b) < 1e-7:
            break
    return round(a, 6), round(b, 6)


def _compute_roc_auc(probs: list[float], labels: list[int]) -> float | None:
    pos = [p for p, y in zip(probs, labels) if y == 1]
    neg = [p for p, y in zip(probs, labels) if y == 0]
    if not pos or not neg:
        return None
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return round(wins / (len(pos) * len(neg)), 4)


def evaluate_predictions(
    probs: list[float],
    labels: list[int],
    *,
    top_k_ratio: float = 0.25,
    bins: int = 5,
) -> dict:
    n = len(labels)
    eps = 1e-6
    brier = sum((p - y) ** 2 for p, y in zip(probs, labels)) / n
    log_loss = -sum(
        y * math.log(min(max(p, eps), 1.0 - eps)) + (1 - y) * math.log(min(max(1.0 - p, eps), 1.0 - eps))
        for p, y in zip(probs, labels)
    ) / n

    # 分桶可靠性图与期望校准误差（ECE）
    reliability_bins = []
    ece = 0.0
    for idx in range(bins):
        low = idx / bins
        high = (idx + 1) / bins
        bucket = [
            (p, y)
            for p, y in zip(probs, labels)
            if (low <= p < high) or (idx == bins - 1 and low <= p <= high)
        ]
        if bucket:
            mean_p = sum(p for p, _ in bucket) / len(bucket)
            emp_rate = sum(y for _, y in bucket) / len(bucket)
            gap = abs(mean_p - emp_rate)
            ece += (len(bucket) / n) * gap
            reliability_bins.append(
                {
                    "bin_range": [round(low, 2), round(high, 2)],
                    "count": len(bucket),
                    "mean_predicted_prob": round(mean_p, 4),
                    "empirical_failure_rate": round(emp_rate, 4),
                    "abs_gap": round(gap, 4),
                }
            )
        else:
            reliability_bins.append(
                {
                    "bin_range": [round(low, 2), round(high, 2)],
                    "count": 0,
                    "mean_predicted_prob": None,
                    "empirical_failure_rate": None,
                    "abs_gap": None,
                }
            )

    k = max(1, int(math.ceil(n * top_k_ratio)))
    ranked = sorted(zip(probs, labels), key=lambda pair: pair[0], reverse=True)
    top_hits = sum(y for _, y in ranked[:k])
    total_pos = sum(labels)
    precision_at_k = round(top_hits / k, 4)
    recall_at_k = round(top_hits / total_pos, 4) if total_pos > 0 else None

    return {
        "brier_score": round(brier, 5),
        "log_loss": round(log_loss, 5),
        "ece": round(ece, 5),
        "roc_auc": _compute_roc_auc(probs, labels),
        "top_k_count": k,
        "precision_at_top_k": precision_at_k,
        "recall_at_top_k": recall_at_k,
        "reliability_bins": reliability_bins,
    }


def run_calibration_evaluation(
    samples: list[dict],
    *,
    failure_type: FailureType,
    horizon_days: int,
    lookback_days: int,
    top_k_ratio: float = 0.25,
) -> dict:
    ordered = sorted(
        samples,
        key=lambda row: (row["as_of_utc"], row["equipment_code"]),
    )
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                [r["equipment_code"], r["as_of_utc"], r["risk_score"], r["label"]]
                for r in ordered
            ],
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()

    n_total = len(ordered)
    base_meta = {
        "failure_type": failure_type,
        "failure_definition": FAILURE_TYPE_DEFINITIONS[failure_type],
        "horizon_days": horizon_days,
        "lookback_days": lookback_days,
        "validation_method": "chronological_holdout_30pct",
        "dataset_sha256": fingerprint,
        "total_samples": n_total,
        "policy": {
            "min_total_samples": MIN_TOTAL_SAMPLES,
            "min_class_count_train": MIN_CLASS_COUNT_TRAIN,
            "min_class_count_holdout": MIN_CLASS_COUNT_HOLDOUT,
            "max_validated_ece": MAX_VALIDATED_ECE,
        },
    }

    if n_total < MIN_TOTAL_SAMPLES:
        return {
            **base_meta,
            "calibration_status": "DEGRADED_INSUFFICIENT_LABELS",
            "is_calibrated": False,
            "recommended_mode": "HEURISTIC_RANKING_ONLY",
            "degradation_reason": f"带标签历史样本数仅 {n_total} 条，低于校准最低要求 {MIN_TOTAL_SAMPLES} 条",
            "platt_parameters": None,
            "baselines": None,
            "calibrated_model": None,
        }

    split_idx = int(n_total * 0.7)
    train_rows = ordered[:split_idx]
    holdout_rows = ordered[split_idx:]
    train_labels = [r["label"] for r in train_rows]
    holdout_labels = [r["label"] for r in holdout_rows]

    train_pos = sum(train_labels)
    train_neg = len(train_labels) - train_pos
    holdout_pos = sum(holdout_labels)
    holdout_neg = len(holdout_labels) - holdout_pos

    split_summary = {
        "train_samples": len(train_rows),
        "train_positives": train_pos,
        "holdout_samples": len(holdout_rows),
        "holdout_positives": holdout_pos,
        "train_end_utc": train_rows[-1]["as_of_utc"],
        "holdout_start_utc": holdout_rows[0]["as_of_utc"],
    }

    if (
        train_pos < MIN_CLASS_COUNT_TRAIN
        or train_neg < MIN_CLASS_COUNT_TRAIN
        or holdout_pos < MIN_CLASS_COUNT_HOLDOUT
        or holdout_neg < MIN_CLASS_COUNT_HOLDOUT
    ):
        return {
            **base_meta,
            **split_summary,
            "calibration_status": "DEGRADED_INSUFFICIENT_LABELS",
            "is_calibrated": False,
            "recommended_mode": "HEURISTIC_RANKING_ONLY",
            "degradation_reason": "训练集或时间留出验证集正负故障标签不足，无法完成有效概率校准",
            "platt_parameters": None,
            "baselines": None,
            "calibrated_model": None,
        }

    train_scores = [r["risk_score"] for r in train_rows]
    holdout_scores = [r["risk_score"] for r in holdout_rows]

    # 基线 1：先验发生率基线（常数预测训练集故障率）
    prevalence = train_pos / len(train_labels)
    prev_probs = [prevalence] * len(holdout_labels)
    prev_metrics = evaluate_predictions(prev_probs, holdout_labels, top_k_ratio=top_k_ratio)

    # 基线 2：既有未校准启发式 Sigmoid
    heur_probs = [heuristic_sigmoid_probability(s) for s in holdout_scores]
    heur_metrics = evaluate_predictions(heur_probs, holdout_labels, top_k_ratio=top_k_ratio)

    # 校准模型：Platt 逻辑回归校准
    slope_a, intercept_b = fit_platt_calibration(train_scores, train_labels)
    cal_probs = [sigmoid(slope_a * (s / 100.0) + intercept_b) for s in holdout_scores]
    cal_metrics = evaluate_predictions(cal_probs, holdout_labels, top_k_ratio=top_k_ratio)

    brier_prev = prev_metrics["brier_score"]
    brier_heur = heur_metrics["brier_score"]
    brier_cal = cal_metrics["brier_score"]
    bss = round(1.0 - (brier_cal / brier_prev), 4) if brier_prev > 0 else 0.0
    improvement_vs_heur = round(brier_heur - brier_cal, 5)

    reasons: list[str] = []
    if slope_a <= 0:
        reasons.append("校准斜率非正（风险分与故障标签无正向单调关系）")
    if brier_cal >= brier_prev:
        reasons.append("校准模型 Brier 分数未优于先验发生率基线")
    if brier_cal >= brier_heur:
        reasons.append("校准模型 Brier 分数未优于既有启发式基线")
    if cal_metrics["ece"] > MAX_VALIDATED_ECE:
        reasons.append(f"时间留出集期望校准误差 ECE={cal_metrics['ece']} 超过上限 {MAX_VALIDATED_ECE}")

    validated = not reasons
    return {
        **base_meta,
        **split_summary,
        "calibration_status": "CALIBRATED_VALIDATED" if validated else "CALIBRATION_REJECTED_USE_BASELINE",
        "is_calibrated": validated,
        "recommended_mode": "CALIBRATED_PLATT" if validated else "HEURISTIC_RANKING_ONLY",
        "rejection_reasons": reasons,
        "platt_parameters": {"slope_a": slope_a, "intercept_b": intercept_b, "score_scale": 100.0},
        "baselines": {
            "prevalence_baseline": {"predicted_rate": round(prevalence, 4), **prev_metrics},
            "heuristic_sigmoid_baseline": heur_metrics,
        },
        "calibrated_model": {
            **cal_metrics,
            "brier_skill_score_vs_prevalence": bss,
            "brier_improvement_vs_heuristic": improvement_vs_heur,
        },
    }


def utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
