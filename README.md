# 青篓周转·折叠生鲜筐返仓分线

结合返仓称重、锁扣回弹及表面检测，把周转筐分派装筐、洗筐和五金复检线。

青篓周转运营仓，12 人轮班接收市场退回的多规格折叠周转筐。退筐先称重再由夹具测锁扣回弹。操作员用三张手工记号表分派洗筐、待装筐和锁扣台。

- 轻污和湿筐可能具有相同总重。
- 磨损锁扣在角载不均时才出现回弹异常。
- 不确定样本进入任何自动队列都会造成返流。

**上游** 退筐称重偏差、视觉残留评分、锁扣回弹、角载差与质检抽样真值。

**下游** 返仓领班获得三条线的筐编号、需人工复核编号和置信度。

## 业务接口

| 模块 | 接口 |
|---|---|
| 返仓筐检测批 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 筐体自动分线 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 分线与复核结果 | `GET /api/domain/return-lanes/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 返仓分线配载单 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 整班回筐预计 | `POST /api/domain/forecasts` 提交三片区材料生成版本，`GET /api/domain/forecasts` 版本列表，`GET /api/domain/forecasts/latest?shift_date=&shift=` 读最新版，`GET /api/domain/forecasts/{id}` 读指定版本 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**极端随机树多分类与低置信度复核**

用标注参考筐训练固定 seed 的 ExtraTreesClassifier，各树随机选择可用特征与切分阈值，再以类别概率集平均。仅在留出筐计算宏 F1 与各类召回。待处理筐的最高类别概率低于阈值就进入人工复核，分类保留概率依据。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 样本编号 | text |
| `split` | 阶段 | 参考 / 留出 / 待处理 |
| `mass_delta` | 相对空筐增重（克） | -80–1200 |
| `residue` | 残留评分 | 0–100 |
| `rebound` | 锁扣回弹（毫米） | 0–20 |
| `corner_gap` | 四角受载极差（毫米） | 0–20 |
| `track` | 人工分线 | 可叠放 / 先清洗 / 锁扣返修 · 可空 |

运行参数 `confidence` 默认 0.72，范围 0.34–1。分派概率不足时送人工复测台。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19505/healthz
```

API `http://127.0.0.1:19505`，OpenAPI 入口 `/docs`，数据库端口 `18005`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19505/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `青篓_周转筐回库台架_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 06:40 收到 240 标注筐、75 留出筐和 7 待分线筐。
2. 06:55 导入质检台与视觉读数。
3. 07:00 以 0.72 概率门槛提交分线。
4. 07:02 检查三类的独立留出召回。
5. 07:10 确认 QL-P01 叠放、QL-P02 清洗、QL-P03 锁扣维修。
6. 07:15 下载分线单并将待确认筐放到人工复测台。

## 整班回筐预计（洗筐 / 锁扣排产）

开班前三张片区交接单给出整班回筐总量（如 A 片 9,000 筐、C 片 3,000 筐），领班据此排洗筐与锁扣工位。三片抽检比例相差数倍，早晚班对调比例而回筐构成不变。旧的全仓统一放大倍率不区分片区抽样率，小片区抽检少、预计忽高忽低，常把洗筐工位排满而锁扣台空等。

`POST /api/domain/forecasts` 按片区分层估计三条线（先清洗 / 锁扣返修 / 可叠放）的整班筐数，仅依赖标准库：

1. **分层统计**：每个片区独立统计三条线抽检计数与抽检量；
2. **经验贝叶斯收缩**：片区线占比向「按整班总量加权的全仓经验占比」收缩，自身权重 `n/(n+κ)`、先验权重 `κ/(n+κ)`（`κ=24`）。抽检越少的片区收缩越强，小片区不再因几筐抽检大幅摆动；锚点按总量加权，对早晚班抽样率对调不敏感；
3. **最大余数法配平**：收缩占比乘片区整班总量后取整，各片区与三条线的预计之和严格等于交接单总量。

输入为三片区材料（分析员提交，观察员只读）：

```json
{
  "shift_date": "2026-12-08", "shift": "早班",
  "areas": [
    {"area": "A", "shift_total": 9000, "sample_rate": 0.34,
     "sampled": [{"sample_id": "A-00001", "lane": "先清洗"}]}
  ]
}
```

工程保证：

- **版本化**：同班次每次新材料生成递增版本；失败（材料不齐、口径不成立）在写库前拒绝，旧版完整保留；
- **幂等去重**：同一 `sample_id` 重试上传不重复计入；相同材料指纹命中既有版本，不产生新版本；
- **三片区门槛**：A/B/C 材料不齐直接 422，不出新版；
- **规模与资源**：单次抽检筐上限 5,000；纯标准库实现，实测 5,000 筐约 1–2 ms、进程峰值内存 < 25 MiB（要求 ≤20 秒、≤256 MiB）；
- **偏差**：蒙特卡洛（早晚班抽样率交替、抽检约 4,400–4,900 筐）下三条线整班预计的最大相对偏差中位约 2.7%、90 分位约 5.2%，约 96% 批次不超过 6%。固定抽样量下尾部偏差来自二项抽样噪声这一统计地板，极低抽样压力场景下分层估计仍明显优于统一倍率老办法。

离线验证无需 Docker，使用临时 SQLite 库：

```bash
python3 -I verify/forecast_check.py        # 算法：蒙特卡洛精度、对调不变性、幂等、口径、性能
python3 -I verify/integration_forecast.py  # 服务与 HTTP：版本化、失败保留旧版、权限、审计
```

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
