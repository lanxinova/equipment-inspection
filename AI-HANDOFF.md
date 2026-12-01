# 设备点检、定期工作与缺陷 · AI 交接

仓库 `lanxinova/equipment-inspection`，默认分支 `main`，本指南核对的源码提交 `bf3084c75fdf45a6447fdf02ca0eb2dbb87dcbd7`。

## 接手顺序

读取 [AGENTS.md](AGENTS.md)、[README.md](README.md) 和主仓 [AI 导入指南](https://github.com/lanxinova/smart-power-plant/blob/main/AI-IMPORT.md)。开发前对照中央任务台账、目标分支和 Git 状态。复现时按需检出本页固定提交。

## 业务链路

路线配置和测点绑定 → 手工或定时生成任务 → 提交点检记录 → 异常生成缺陷 → 检修验收；设备可配置周期维护与计量检定临期/到期提醒及续期闭环。

## 源码入口

- [backend/app/api/routes_api.py](backend/app/api/routes_api.py)
- [backend/app/api/tasks.py](backend/app/api/tasks.py)
- [backend/app/services/chemistry.py](backend/app/services/chemistry.py)
- [backend/app/services/calibration.py](backend/app/services/calibration.py)
- [backend/app/services/risk_calibration.py](backend/app/services/risk_calibration.py)
- [backend/app/api/predictive.py](backend/app/api/predictive.py)
- [backend/app/api/defects.py](backend/app/api/defects.py)
- [frontend/src/pages/TaskList.tsx](frontend/src/pages/TaskList.tsx)
- [frontend/src/pages/PredictiveMaintenance.tsx](frontend/src/pages/PredictiveMaintenance.tsx)
- [frontend/src/utils/predictiveCalibration.ts](frontend/src/utils/predictiveCalibration.ts)

## 改动时优先核查

- 任务冻结检查项与规程引用，历史任务沿既有路径读取。化学路线支持班次、周期、累计小时和条件触发；设备周期维护与检定提醒按周期与阶段幂等去重。检查重放是否只保留一条记录并且不重复创建缺陷。
- 修改模型时检查 SQLite/PostgreSQL 升级及原有任务。改安全联动时同时查 plant-safety 接收端与重复交付回归。

## 局部回归

按仓内 README 和 [CI 配置](.github/workflows/quality.yml) 安装依赖。建议先在新终端复跑任务相关用例，再按 CI 扩大验证范围。

```bash
cd backend
python -m pytest -q tests/test_predictive_calibration.py tests/test_calibration_reminders.py tests/test_chemistry_trigger.py tests/test_clause_snapshot.py tests/test_record_replay.py
```

界面改动在 `frontend/` 运行 `npm ci && npm run build`。交接时保存实际 SHA、复跑结果与未覆盖边界。演示和验证使用虚构数据。
