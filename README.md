# 电厂设备的数字工长 · 设备点检与缺陷管理系统

## 迭代更新：库存数量边界与恢复目标隔离

库存写入要求有限非负数量、最多两位小数，并在事务锁内检查累计上限；盘点现在可将实际库存归零。恢复工具提前拒绝会被 PostgreSQL 客户端重新解释的特殊库名，保证预检和恢复指向同一数据库。[库存回归与边界](docs/STOCK-CONSISTENCY.md) · [恢复操作说明](docs/BACKUP-RESTORE.md) · [本次集成与验证](docs/RELEASE-BASELINE-20261003.md)。

## 迭代更新：并发领料与采购到货

同一备件的出入库和采购收货共用事务写锁，等锁后刷新库存及采购状态，避免并发领料漏扣库存、入库丢失更新或完成采购单重复收货。新增 SQLite 与真实 PostgreSQL 回归验证库存、流水和失败回滚。[复现、验证与面试讲解](docs/STOCK-CONSISTENCY.md)。

采购分批收货支持稳定 UUID，响应丢失后刷新仍可确认原请求，库存只增加一次。正式升级新增 `0003_purchase_receipts`，旧客户端无标识仍按每次累计。[重试与恢复说明](docs/PURCHASE-RECEIPT-REPLAY.md)。

采购提交、批准、驳回、推送、取消与收货共用锁并在等待后刷新状态，避免已取消单复活或已完成收货被旧请求取消；审批/推送状态与审计同事务。[状态竞争与推送边界](docs/PURCHASE-STATE-CONSISTENCY.md)。

绝对盘点需携带读取时的库存版本，期间发生出入库或首次采购收货则返回409，刷新并核对后重新盘点；前端保留冲突基准并要求重新输入。旧盘点客户端需升级，IN/OUT约定保留，无新增迁移。[盘点版本与客户端兼容](docs/STOCKTAKE-SNAPSHOT.md)。

## 持续迭代：数据库版本与隔离恢复

新增冻结的 Alembic 基线及升级前结构检查；正式启动只检查版本，演示、种子数据使用同一升级入口。备份通过 SQLite backup API 或 PostgreSQL 快照导出，恢复必须使用独立空库，并核对散列、表行数与外键。[迁移矩阵](docs/DATABASE-MIGRATIONS.md) · [备份恢复](docs/BACKUP-RESTORE.md)。

## 持续迭代：明确区分演示与正式模式

默认正式模式要求有效签名密钥，不自动创建固定密码账户。演示账户必须显式设置 `APP_MODE=demo`；正式模式使用独立命令初始化管理员。补充五角色接口矩阵、初始化事务与审计测试。[配置、初始化、升级注意事项](docs/RUNTIME-SECURITY.md)。

## 持续迭代：验收与点检的一致性

同设备的异常点检、手动缺陷上报和验收共享事务写入顺序；等待后重新读取状态，避免重复验收、丢失恢复分数或用旧状态覆盖新点检。验收显式排除当前缺陷，只有没有其他未结缺陷时才恢复运行。[失败复现、加锁取舍与验证范围](docs/VERIFICATION-CONCURRENCY.md)。

## 持续迭代：PostgreSQL 并发写入验证

新增真实 PostgreSQL 事务回归与独立 CI 检查，覆盖重传、内容冲突、账户/角色校验、不同任务并发、写入回滚及旧唯一索引升级。运行时缺陷单号改为 `DF-YYYYMMDD-<32 位 UUID>`，避免计数分配撞号；点检健康度在数据库内原子扣减，保留 0 分，避免不同任务相互覆盖。已有编号保留。[运行方式、兼容性与覆盖边界](docs/POSTGRESQL.md)。

## 求职展示更新：可靠离线点检

同一账户、同一任务测点、同一内容重传可返回原记录；内容冲突返回 409 并保留原数据。数据库唯一索引与事务锁防止重复入账；离线队列绑定录入账户，并将冲突标记为待核对。

[设计取舍、五分钟演示与面试追问](docs/INTERVIEW.md) · [自动化回归用例](backend/tests/test_record_replay.py)

**面试前一条命令自检：** 安装后端应用和开发依赖后，在 `backend` 执行 `python interview_demo.py --output interview-evidence.json`。脚本在临时数据库中使用真实登录与 API，验证点检异常、重传去重、冲突拒绝、派工、检修、驳回重修、验收关闭和审计日志。[运行方式与讲解路线](docs/DEMO.md)

> ⚙️ 电厂里上千台设备从锅炉到冷却塔，关键设备一停 = 整个机组停。但巡检全靠纸本子、口头交代——谁该巡哪台、几点巡、漏巡了没人盯；发现的小问题（轴温偏高、阀门内漏）没传到检修工那里就忘了；等小问题熬成大故障，已经晚了。

**这套系统把电厂上千台设备从"巡 → 修 → 验"串成一条数字闭环**：手机扫设备上的 QR 码就开点检，录入异常自动按设备等级（A/B/C）开缺陷工单；派工、检修、验收走完整状态机，每一步都有人、有时间、有签名；备件领用同步扣库存；`CRITICAL` 缺陷自动推到[安全管理系统](https://github.com/nizuowanzhenbang/plant-safety)立项整改。点检员在矿区/汽机房没信号？离线照样干，回到办公区自动同步。

> ⚠️ **免责声明**：本系统是 **厂内运维管理工具**，不能替代两票（工作票/操作票）的纸质归档（即便系统支持电子签名也建议保留纸质副本作为合规依据）。

---

## ⚡ 30 秒看明白你能用它做什么

| 你是谁 | 它帮你做什么 |
|---|---|
| 🧰 设备主管 | 派工、验收、看健康度倒序榜、决定哪台设备进检修 |
| 👷 点检员 | 手机扫 QR → 录测点 → 上传照片，异常当场建缺陷；离线也能点 |
| 🔧 维修工 | 接派工 → 开始检修 → 提交修复，自动联动备件领用 |
| 📦 仓管 | 看低库存预警、做出入库流水、低于安全库存自动建采购申请 |
| 🏢 设备部主任 | 大屏一眼看完今天的点检完成率、未结缺陷、SLA 达成率 |

---

## ✨ 核心场景

### 📱 手机扫码点检：3 秒进入录入页
设备上贴一张 QR 码，点检员手机打开 PWA → 扫码 → 自动拉出该设备的点检项 → 录数 → 拍照 → 提交。不用记编号、不用翻菜单。

> 💡 **离线也能干**：地下汽机房没信号？记录暂存浏览器 IndexedDB，回到办公区自动同步上传。

### 🔁 缺陷工单闭环：从异常到关闭，谁干的、几点干的、签了字
```
点检异常 → NEW（自动建单）→ ASSIGNED（派工）→ IN_REPAIR（开修）→ REPAIRED（提交）→ VERIFIED（验收关闭）
                                                                          ↓ 不通过
                                                                       回到 IN_REPAIR
```

- **设备等级 × 测点异常** = 自动决定缺陷严重度
  | 设备等级 | ABNORMAL | SEVERE |
  |---|---|---|
  | A（关键） | MAJOR | CRITICAL |
  | B（重要） | MINOR | MAJOR |
  | C（一般） | MINOR | MAJOR |

- **SLA 自动盯**：CRITICAL 4 小时 / MAJOR 24 小时 / MINOR 72 小时，超期飘红 `OVERDUE`
- **健康度算法**：缺陷扣分（CRITICAL -15、MAJOR -8、MINOR -3），验收回弹，可用率一目了然

### ✍️ 两票电子签名：工作票 / 操作票走完闭环
- **工作票** `WT-YYYYMMDD-NNNN`：第一种 / 第二种 / 紧急抢修
  起草 → 签发（设备主管）→ 许可（许可人）→ 开工 → 终结 → 归档
- **操作票** `OT-YYYYMMDD-NNNN`：停电 / 送电 / 倒闸
  审核 → 批准 → 逐步执行（每步记录 PASS/FAIL）→ 完成
- 每个签字节点 **HMAC-SHA256 二次密码**，签名链可一键重算验签
- 工作票"许可开工"自动转设备 `MAINTENANCE`，"归档"且无其它在工票自动恢复 `RUNNING`
- 工作票详情可一键 A4 排版打印（浏览器原生 print 即出 PDF）

### 🔮 预测性维护：哪台设备最该重点关注
综合风险分 = 缺陷数(30%) + CRITICAL 数(25%) + 点检异常(15%) + 健康度衰减(20%) + 设备等级加成 + 状态加成。给每台设备打 0–100 风险分 + 失效概率 + 处置建议，散点图直接看出 Top 30 重点设备。

### 📦 备件闭环 → 采购联动
- 缺陷 / 工作票 关联备件领用，出库自动扣库存
- `stock_qty < min_qty` 列表/Dashboard 自动标红
- **低库存自动批量建采购申请** → 推送到[燃料/物资采购系统](https://github.com/nizuowanzhenbang/fuel-procurement) → 到货后自动入库（StockMovement IN）

### 🔌 联动安全管理系统
`CRITICAL` 缺陷落库即推送到 [plant-safety](https://github.com/nizuowanzhenbang/plant-safety) 建一条重大隐患单（14 天整改期），失败 5 分钟自动重试，缺陷列表显示联动状态 + 隐患单号。

> 🧩 配 `SAFETY_SYSTEM_URL=http://localhost:8000` + 两侧 `INTEGRATION_SECRET` 一致即可。

---

## 🚀 快速开始

### Docker Compose 本地演示

```bash
docker compose -p equipment-demo up -d --build --wait
# 前端 http://localhost:8080
# 后端 http://localhost:8003/docs
# 默认本地上传存储；外部 S3/MinIO 配置见 docs/REPRODUCIBLE-DEPLOYMENT.md
# 此编排显式使用 APP_MODE=demo；演示账户 admin / admin123
```

### 本地开发

```bash
# 后端
cd backend
pip install --require-hashes -r requirements.lock
cp .env.demo.example .env  # 仅限新目录；已有 .env 请手动设置 APP_MODE=demo，勿覆盖
python seed_data.py      # 5 用户 + 18 设备 + 3 路线 + 一周任务 + 8 个典型缺陷
uvicorn app.main:app --port 8003 --reload --no-access-log

# 前端
cd frontend
npm install
npm run dev              # http://localhost:5175
```

PowerShell 可用 `Copy-Item .env.demo.example .env`（先确认没有现有 `.env`）。正式模式请按 [运行与账户说明](docs/RUNTIME-SECURITY.md) 配置密钥并初始化管理员。

## 🔐 演示模式账户

| 用户名 | 密码 | 角色 |
|---|---|---|
| `admin` | `admin123` | 管理员（全部） |
| `inspector` | `inspector123` | 点检员（任务/录入） |
| `repairman` | `repairman123` | 维修工（检修） |
| `supervisor` | `supervisor123` | 设备主管（派工/验收） |
| `viewer` | `viewer123` | 只读 |

> 仅 `APP_MODE=demo` 创建以上账户。切换模式不会删除或重置既有用户；旧演示库需备份、检查并处理演示凭证后再考虑正式使用。

---

## 📋 业务规则速查

| 项 | 规则 |
|---|---|
| 设备分级 | A 关键 / B 重要 / C 一般 |
| 设备状态 | RUNNING ⇄ STANDBY / MAINTENANCE → DECOMMISSIONED |
| SLA | MINOR 72h / MAJOR 24h / CRITICAL 4h |
| 健康度 | 初始 100，缺陷扣分（-3 / -8 / -15），验收回弹 |
| 编号规则 | 设备 `EQ-{SYS}-NNNN` / 任务 `TK-YYYYMMDD-NNNN` / 新缺陷 `DF-YYYYMMDD-<32 位 UUID>`（旧序号保留）/ 工作票 `WT-YYYYMMDD-NNNN` / 操作票 `OT-YYYYMMDD-NNNN` |

---

## 🛠️ 技术栈

| 层 | 选型 |
|---|---|
| 后端 | FastAPI · SQLAlchemy 2 · Pydantic v2 · APScheduler · JWT · boto3 · segno |
| 前端 | React 18 · TypeScript · Ant Design 5 · ECharts · Zustand · Vite · PWA(SW + IndexedDB) |
| 数据 | SQLite（开发）/ PostgreSQL 16（生产） |
| 存储 | 本地 disk / S3 / MinIO / 阿里云 OSS 可切换 |
| 端口 | 后端 `8003` / 前端 `5175`（容器 `8080`） |

## 📁 核心模型（14 张表）

`User · Equipment · InspectionRoute · InspectionPoint · InspectionTask · InspectionRecord · Defect · WorkTicket · OperationTicket · OperationTicketTemplate · SparePart · StockMovement · PurchaseRequest · AuditLog`

---

## 🔗 智慧发电厂全家桶中的位置

本项目是 [smart-power-plant](https://github.com/nizuowanzhenbang/smart-power-plant) 七大子系统中的"设备运维"模块，已对接：

| 系统 | 关系 |
|---|---|
| [plant-safety](https://github.com/nizuowanzhenbang/plant-safety) | `CRITICAL` 缺陷 → 推送重大隐患单（已实现） |
| [fuel-procurement](https://github.com/nizuowanzhenbang/fuel-procurement) | 备件采购申请 → 推送物资采购单（已实现） |
| [emission-monitoring](https://github.com/nizuowanzhenbang/emission-monitoring) | CEMS `FAULT` → 自动建点检缺陷（v3.1 规划） |

---

## 🚧 路线图（已实现 + 规划）

详细版本变更见下方分段，简要：

- ✅ **v1.0**：设备 + 路线 + 任务 + 缺陷工单全闭环
- ✅ **v2.0**：APScheduler 定时调度 + plant-safety 联动 + CSV 报表
- ✅ **v2.1**：照片真上传 + WebSocket 实时推送
- ✅ **v2.2**：两票管理 + 预测性维护 + PWA 扫码
- ✅ **v2.3**：备品备件 + 设备 360 全景 + 工作票打印
- ✅ **v2.4**：用户管理 + 操作票模板
- ✅ **v2.5**：QR 批量打印 + 审计日志
- ✅ **v3.0**：对象存储 + 两票电子签名 + PWA 离线点检 + 备件采购联动 + Docker Compose
- 🚧 **v3.1**：与 emission-monitoring 联动 + 健康度时间加权 + WebSocket Redis pubsub

<details>
<summary>📜 各版本详细变更（点击展开）</summary>

### v2.0
- 内置 APScheduler（4 个 job：超期扫描 / 漏检扫描 / 任务自动生成 / 联动重试）
- plant-safety 联动 + 失败重试
- CSV 导出 + 月度报表页面 + 调度器状态面板

### v2.1
- 照片真上传（本地 disk）
- WebSocket 实时推送 CRITICAL / OVERDUE / MISSED / 联动事件

### v2.2
- 工作票 + 操作票全闭环（关联缺陷工单，许可开工自动转设备状态）
- 预测性维护风险算法 + 散点图
- PWA + QR 扫码点检（BarcodeDetector + 手动输入降级）

### v2.3
- 备品备件 + 出入库流水 + 低库存预警
- 设备 360 全景（90 天点检 + 缺陷 + 工作票 + 备件耗用）
- 工作票 A4 打印视图
- plant-safety v1.1 接收接口（首个跨系统真闭环）

### v2.4
- 用户管理（ADMIN-only CRUD + 重置密码 + 启停）
- 操作票模板库

### v2.5
- 设备 QR 批量打印页（segno SVG，A4 4 列网格）
- 审计日志（关键写操作打点）

### v3.0
- 对象存储抽象（S3 / MinIO / OSS）+ 预签名 URL
- 两票电子签名（HMAC-SHA256 + 二次密码 + 签名链验签）
- PWA 离线点检（IndexedDB 队列 + 自动同步）
- 备件采购申请闭环（手工 + 低库存自动）→ fuel-procurement 联动
- Docker Compose 一键启动（4 服务）

</details>

## 📜 项目声明

面向电力信息化与后端架构展示的个人软件原型（[数智化电厂 12 模块作品集](https://github.com/lanxinova/smart-power-plant) · [在线交互演练台](https://lanxinova.github.io/power-plant.html)），全部采用模拟场景与虚构数据。

### 预测性维护风险校准与时间留出评估（PP-070）

- `GET /api/predictive/ranking` 显式标注启发式未校准边界（`is_calibrated_probability: false`、`probability_mode: "HEURISTIC_UNCALIBRATED"`、`target_failure_mode: "MAJOR_OR_CRITICAL_DEFECT"`、`horizon_days: 30`）。
- 新增 `POST /api/predictive/calibrate` 与 `POST /api/predictive/backtest`：定义明确故障类型与预测窗口 `(as_of, as_of + horizon_days]`，采用严格按时间顺序切分的 30% 时间留出验证集，对比先验发生率基线、未校准启发式 Sigmoid 基线与 Platt 逻辑回归校准模型的 Brier Score、Brier Skill Score、ECE、ROC-AUC 与分桶可靠性图；标签不足或校准未优于基线时显式降级为排序模式。


## 持续维护

[开发与验收说明](docs/MAINTENANCE.md)：自动检查、回归测试与演示边界。

部署、依赖锁和浏览器验收见 [可重复部署](docs/REPRODUCIBLE-DEPLOYMENT.md)。

### 燃料培训点检与条款追溯

在本地 askdoc 使用 `clauses cite` 导出已审核的虚构条款 JSON。有写权限的用户在「点检路线 → 查看测点 → 绑定规程条款」粘贴引用。手工和定时生成的任务会保存当时的测点、检查项、标准和条款快照。修改模板只影响后续生成的任务，可在任务详情展开条款核对版本、页码和内容。旧数据库升级后，原任务仍按原方式读取测点，来源保留为空。此功能用于离线培训及辅助管理，正式作业按现行规程、两票和现场授权执行。

### 化学定期工作与仪表异常（离线演练）

用已有设备台账中的模拟仪表建立点检路线。通过 `POST /api/routes` 添加 `chemistry_rule`，每条路线选一条规则，测点仍可绑定规程条款。下表数值仅用于演练。

| 触发方式 | chemistry_rule 示例 | 生成时机 |
|---|---|---|
| 班次 | `{"kind":"SHIFT","anchor":"2030-01-01T08:00:00+08:00"}` | 从指定班次起点每 8 小时 |
| 定周期 | `{"kind":"PERIOD","anchor":"2030-01-01T00:00:00Z","interval_hours":72}` | 起点及之后每 72 小时 |
| 累计运行 | `{"kind":"RUNTIME","interval_hours":24}` | 人工累计表读数进入新的 24 小时区间 |
| 条件 | `{"kind":"CONDITION","metric":"模拟仪表偏差","unit":"%","threshold":5}` | 首次达到示例阈值，降到阈值以下后可再次触发 |

时钟调度生成当前到期时段的任务，停机跨过多个时段只生成当前一项。累计运行规则从表读数零起算，读数跨多档也只产生一次核对。条件持续满足期间保留同一轮触发。为保留观测口径，规则在创建路线时固定；变更口径可停用旧路线并建新路线。

路线详情可提交带时间的离线观测。等价 API 为 `POST /api/routes/{id}/chemistry-observations`，例如累计读数 `{"observed_at":"2030-01-02T08:00:00+08:00","value":24}`；时钟演练只传时间。返回 `data.task_id` 指向对应任务，无需任务时为空。最近一次同时间同读数可重传；累计/条件观测早于最近时间、同时间不同值或运行小时倒退时返回 409。每次运行使用同一路线锁保护任务与观测状态，异常时整笔回滚。

化学触发任务使用 CH 编号，任务详情展示规则、触发时间、读数、操作者和生成时的测点/条款。点检员在相应仪表测点录入 ABNORMAL 或 SEVERE 后，由现有点检流程生成设备缺陷，可由记录的 defect_id 追溯派工与验收；重复提交同一记录返回原缺陷关联。本功能输入为离线时钟或手工演练值，未连接厂站设备、生产控制或仪表采集。既有库使用 `python -m app.migrate upgrade` 后以 `python -m app.migrate check` 检查，历史任务保留原记录。

### 设备周期维护与计量检定提醒（PP-130）

有写权限的用户通过 `PUT /api/equipments/{id}/calibration-plan` 为运行或备用设备配置周期检定（`CALIBRATION`）或周期维护（`MAINTENANCE`）计划，指定周期天数 `interval_days`、临期提前天数 `lead_days`（`< interval_days`）、上次完成日 `last_completed_on` 及可选证书号与规程引用。

- 只读查询：`GET /api/equipments/calibration-status?as_of=YYYY-MM-DD` 返回 `OK`、`DUE_SOON`（临期）、`OVERDUE`（到期/超期）状态而不改写数据库。
- 幂等提醒扫描：`POST /api/equipments/calibration-scan`（及定时任务 `sweep_calibration_reminders`）使用设备行锁按周期（`cycle`）与阶段（`DUE_SOON` → `OVERDUE`）去重，重复扫描或并发扫描同一阶段不重复发出提醒；从临期跨入超期时升级发送一次 `OVERDUE` 提醒。
- 复检/维护续期：`POST /api/equipments/{id}/calibration-renewals` 校验完成日期不早于上次记录，推进至下一周期并重置提醒窗口；相同请求可幂等重放，同日篡改证书号返回 `409`。升级迁移目标版本为 `0007_calibration_reminders`。
