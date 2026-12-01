"""验证设备预测性维护故障口径、零时间泄漏历史回测、基线对比与 Platt 概率校准。"""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import create_access_token, get_db
from app.main import app
from app.migrate import upgrade_database
from app.models.defect import Defect, DefectSeverity, DefectStatus
from app.models.equipment import Criticality, Equipment, EquipmentStatus, EquipmentSystem
from app.models.user import User, UserRole
from tests.test_role_boundaries import encoded_password


@pytest.fixture
def pred_ctx(tmp_path, encoded_password):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'predictive_cal.db'}",
        connect_args={"check_same_thread": False},
    )
    upgrade_database(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as db:
        db.add(
            User(
                username="viewer_pred",
                full_name="只读观察者",
                hashed_password=encoded_password,
                role=UserRole.VIEWER,
                is_active=True,
            )
        )
        db.commit()

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    headers = {"Authorization": "Bearer " + create_access_token("viewer_pred")}
    try:
        with TestClient(app) as client:
            yield client, factory, headers
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_ranking_marks_heuristic_uncalibrated_and_calibration_improves_over_baselines(pred_ctx):
    client, factory, headers = pred_ctx

    with factory() as db:
        db.add(
            Equipment(
                code="EQ-CAL-PRED-01",
                name="模拟引风机A",
                equipment_system=EquipmentSystem.AUXILIARY,
                criticality=Criticality.A,
                status=EquipmentStatus.RUNNING,
                health_score=78,
            )
        )
        db.commit()

    rank_resp = client.get("/api/predictive/ranking", headers=headers)
    assert rank_resp.status_code == 200
    top = rank_resp.json()["data"][0]
    assert top["is_calibrated_probability"] is False
    assert top["probability_mode"] == "HEURISTIC_UNCALIBRATED"
    assert top["target_failure_mode"] == "MAJOR_OR_CRITICAL_DEFECT"
    assert top["horizon_days"] == 30

    # 样本不足 -> 显式降级为 HEURISTIC_RANKING_ONLY，禁止声称已校准
    few = [
        {
            "equipment_code": f"EQ-{i}",
            "as_of": (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat(),
            "risk_score": 20.0 if i % 2 == 0 else 75.0,
            "outcome_occurred": bool(i % 2),
        }
        for i in range(10)
    ]
    deg = client.post(
        "/api/predictive/calibrate",
        headers=headers,
        json={"failure_type": "MAJOR_OR_CRITICAL_DEFECT", "horizon_days": 30, "samples": few},
    )
    assert deg.status_code == 200
    assert deg.json()["data"]["calibration_status"] == "DEGRADED_INSUFFICIENT_LABELS"
    assert deg.json()["data"]["is_calibrated"] is False

    # 构造 50 条时间有序样本：启发式 sigmoid 在高分区严重过度自信（真实故障率约 5%~45%，但 sigmoid 给到 0.85+）
    # Platt 校准在时间留出 30% 验证集上应同时优于先验基线与未校准启发式基线
    samples = []
    base_dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for idx in range(50):
        high_risk = (idx % 5) in (3, 4)
        score = 82.0 if high_risk else 22.0
        # 高风险组约 50% 发生故障（偶数次高风险发生），低风险组约 3% 发生故障
        if high_risk:
            occurred = (idx % 2 == 0)
        else:
            occurred = (idx == 5)
        samples.append(
            {
                "equipment_code": f"EQ-SIM-{idx % 10}",
                "as_of": (base_dt + timedelta(days=idx * 2)).isoformat(),
                "risk_score": score,
                "outcome_occurred": occurred,
            }
        )

    cal_resp = client.post(
        "/api/predictive/calibrate",
        headers=headers,
        json={"failure_type": "MAJOR_OR_CRITICAL_DEFECT", "horizon_days": 30, "samples": samples},
    )
    assert cal_resp.status_code == 200, cal_resp.text
    report = cal_resp.json()["data"]
    assert report["calibration_status"] == "CALIBRATED_VALIDATED"
    assert report["is_calibrated"] is True
    assert report["recommended_mode"] == "CALIBRATED_PLATT"
    assert report["calibrated_model"]["brier_score"] < report["baselines"]["heuristic_sigmoid_baseline"]["brier_score"]
    assert report["calibrated_model"]["brier_score"] < report["baselines"]["prevalence_baseline"]["brier_score"]
    assert report["calibrated_model"]["brier_skill_score_vs_prevalence"] > 0
    assert report["calibrated_model"]["ece"] <= 0.15
    assert len(report["calibrated_model"]["reliability_bins"]) == 5

    # 反相关噪声（高风险分反而从不故障）-> 必须拒绝校准并退回基线
    inverted = [{**s, "outcome_occurred": not s["outcome_occurred"]} for s in samples]
    rej = client.post(
        "/api/predictive/calibrate",
        headers=headers,
        json={"failure_type": "CRITICAL_DEFECT_ONLY", "horizon_days": 14, "samples": inverted},
    )
    assert rej.status_code == 200
    assert rej.json()["data"]["calibration_status"] == "CALIBRATION_REJECTED_USE_BASELINE"
    assert rej.json()["data"]["is_calibrated"] is False


def test_zero_leakage_database_backtest_excludes_cancelled_defects(pred_ctx):
    client, factory, headers = pred_ctx

    with factory() as db:
        eqs = []
        for idx in range(10):
            eq = Equipment(
                code=f"EQ-BT-{idx:02d}",
                name=f"模拟辅机-{idx:02d}",
                equipment_system=EquipmentSystem.AUXILIARY,
                criticality=Criticality.A if idx < 4 else Criticality.C,
                status=EquipmentStatus.RUNNING,
                health_score=55 if idx < 4 else 95,
            )
            db.add(eq)
            eqs.append(eq)
        db.flush()

        t0 = datetime(2026, 2, 1, 0, 0)
        seq = 1
        # 给高风险设备在 4 个历史时点前种过去缺陷（特征）及未来窗口内真实 MAJOR 缺陷（标签）；低风险设备放一条 CANCELLED 缺陷验证不误标正类
        for step in range(4):
            cutoff = t0 + timedelta(days=step * 50)
            for idx in range(4):
                db.add(
                    Defect(
                        defect_no=f"DF-BT-PAST-{seq:04d}",
                        equipment_id=eqs[idx].id,
                        severity=DefectSeverity.MAJOR,
                        status=DefectStatus.CLOSED,
                        title="模拟历史轴承振动偏高",
                        reported_at=cutoff - timedelta(days=10),
                        created_at=cutoff - timedelta(days=10),
                    )
                )
                seq += 1
                if (idx + step) % 2 == 0:
                    db.add(
                        Defect(
                            defect_no=f"DF-BT-FUT-{seq:04d}",
                            equipment_id=eqs[idx].id,
                            severity=DefectSeverity.CRITICAL,
                            status=DefectStatus.NEW,
                            title="模拟预测窗内紧急故障",
                            reported_at=cutoff + timedelta(days=12),
                            created_at=cutoff + timedelta(days=12),
                        )
                    )
                    seq += 1
            # 低风险设备添加一条已取消缺陷，不应计入正标签
            db.add(
                Defect(
                    defect_no=f"DF-BT-CAN-{seq:04d}",
                    equipment_id=eqs[8].id,
                    severity=DefectSeverity.CRITICAL,
                    status=DefectStatus.CANCELLED,
                    title="模拟误报已取消缺陷",
                    reported_at=cutoff + timedelta(days=5),
                    created_at=cutoff + timedelta(days=5),
                )
            )
            seq += 1
        db.commit()

    cutoffs = [(datetime(2026, 2, 1, tzinfo=timezone.utc) + timedelta(days=step * 50)).isoformat() for step in range(4)]
    resp = client.post(
        "/api/predictive/backtest",
        headers=headers,
        json={
            "failure_type": "MAJOR_OR_CRITICAL_DEFECT",
            "horizon_days": 30,
            "lookback_days": 35,
            "cutoff_dates": cutoffs,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total_samples"] == 40
    assert data["equipment_count"] == 10
    assert data["cutoff_count"] == 4
    # 4 次截断 × 4 台高风险设备 × 50% 发生率 = 8 个正标签（已取消缺陷不计入！）
    assert data["train_positives"] + data["holdout_positives"] == 8
    assert data["baselines"]["heuristic_sigmoid_baseline"]["roc_auc"] >= 0.85
