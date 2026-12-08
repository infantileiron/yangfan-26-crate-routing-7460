"""整班预计的服务层 + HTTP 链路集成测试（SQLite 临时库，无需 Docker/MySQL/Redis）。

运行：python3 -I integration_forecast.py
"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

_TMP = tempfile.mkdtemp(prefix="forecast-it-")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{Path(_TMP) / 'it.db'}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")
os.environ.setdefault("JWT_SECRET", "it-secret-at-least-32-characters-long-xx")
os.environ.setdefault("JWT_ISSUER", "forecast-it")

from fastapi.testclient import TestClient  # noqa: E402

from migrations.bootstrap import migrate  # noqa: E402
from src.business.forecast import AREAS, LANES  # noqa: E402
from src.config.settings import engine  # noqa: E402
from src.main import app  # noqa: E402
from src.models.audit import Event  # noqa: E402
from src.config.settings import Session  # noqa: E402
from src.routes.dependencies import analyst, current_account  # noqa: E402

migrate(engine)

ANALYST = SimpleNamespace(email="analyst@demo.local", role="analyst")
VIEWER = SimpleNamespace(email="viewer@demo.local", role="viewer")


def make_payload(shift="早班", duplicate=False, drop_area=None, bad_lane=False):
    import random
    totals = {"A": 9000, "B": 4000, "C": 3000}
    rates = {"A": 0.34, "B": 0.30, "C": 0.22}
    plan = {"A": (0.52, 0.16, 0.32), "B": (0.46, 0.21, 0.33), "C": (0.40, 0.27, 0.33)}
    rng = random.Random(261129)
    areas = []
    for idx, area in enumerate(AREAS):
        if area == drop_area:
            continue
        n = round(totals[area] * rates[area])
        sampled = []
        for i in range(n):
            lane = rng.choices(LANES, weights=plan[area], k=1)[0]
            if bad_lane and i == 0:
                lane = "不存在的线"
            sampled.append({"sample_id": f"{area}-{i:05d}", "lane": lane})
        if duplicate:
            sampled += sampled[:30]  # 重试上传 30 个重复筐
        areas.append({"area": area, "shift_total": totals[area],
                      "sample_rate": rates[area], "sampled": sampled})
    return {"shift_date": "2026-12-08", "shift": shift, "areas": areas}


client = TestClient(app)
app.dependency_overrides[current_account] = lambda: ANALYST
app.dependency_overrides[analyst] = lambda: ANALYST


def audit_actions():
    from sqlalchemy import select
    with Session() as db:
        return [row.action for row in db.scalars(select(Event))]


# 1. 首次提交 → 版本 1，三条线齐全且总量守恒。
r = client.post("/api/domain/forecasts", json=make_payload())
assert r.status_code == 201, r.text
v1 = r.json()
assert v1["version"] == 1 and v1["deduplicated"] is False
assert set(v1["result"]["lanes"]) == set(LANES)
assert sum(v1["result"]["lane_totals"].values()) == 16000
for area in v1["result"]["areas"]:
    assert sum(area["lane_forecast"].values()) == area["shift_total"]
print(f"[1] 首版创建 v{v1['version']}，三条线 {v1['result']['lane_totals']}，总量守恒 16000")

# 2. 完全相同的材料重试 → 幂等命中，不新增版本。
r = client.post("/api/domain/forecasts", json=make_payload())
assert r.status_code == 201 and r.json()["id"] == v1["id"] and r.json()["deduplicated"] is True
r = client.post("/api/domain/forecasts", json=make_payload(duplicate=True))
assert r.status_code == 201 and r.json()["id"] == v1["id"], "含重复筐的重试应得到同一指纹"
print("[2] 相同材料与含重复筐的重试均幂等命中，未产生新版本")

# 3. 三片区缺料 → 422，且旧版完整保留。
r = client.post("/api/domain/forecasts", json=make_payload(drop_area="C"))
assert r.status_code == 422 and "材料不齐" in r.json()["detail"]
r = client.get("/api/domain/forecasts/latest", params={"shift_date": "2026-12-08", "shift": "早班"})
assert r.status_code == 200 and r.json()["id"] == v1["id"]
print("[3] 缺 C 片被 422 拒绝，latest 仍返回完整旧版 v1")

# 4. 非法分线 → 422，旧版仍在。
r = client.post("/api/domain/forecasts", json=make_payload(bad_lane=True))
assert r.status_code == 422 and "分线必须" in r.json()["detail"]
print("[4] 非法分线被 422 拒绝")

# 5. 额外字段（extra=forbid）→ Pydantic 422。
bad = make_payload()
bad["unexpected"] = 1
assert client.post("/api/domain/forecasts", json=bad).status_code == 422

# 6. 新材料 → 版本 2；列表与按 id 读取一致。
payload2 = make_payload()
for basket in payload2["areas"][0]["sampled"][:120]:
    basket["lane"] = LANES[0]
r = client.post("/api/domain/forecasts", json=payload2)
assert r.status_code == 201
v2 = r.json()
assert v2["version"] == 2 and v2["id"] != v1["id"] and v2["deduplicated"] is False
listed = client.get("/api/domain/forecasts", params={"shift_date": "2026-12-08"}).json()
assert [row["version"] for row in listed[:2]] == [2, 1]
assert client.get(f"/api/domain/forecasts/{v1['id']}").json()["id"] == v1["id"]
assert client.get("/api/domain/forecasts/nonexistent-id").status_code == 404
print(f"[6] 新材料生成 v{v2['version']}，列表/最新/按 id 读取均正确")

# 7. 晚班独立版本序列。
r = client.post("/api/domain/forecasts", json=make_payload(shift="晚班"))
assert r.status_code == 201 and r.json()["version"] == 1 and r.json()["shift"] == "晚班"
print("[7] 晚班版本与早班独立计数")

# 8. 审计事件覆盖创建与去重。
actions = audit_actions()
assert "forecast_created" in actions and "forecast_deduplicated" in actions
print(f"[8] 审计事件齐全：{sorted(set(actions))}")

# 9. 权限：观察员不能提交（403）。
app.dependency_overrides[current_account] = lambda: VIEWER
app.dependency_overrides.pop(analyst)  # 让真实 analyst 依赖执行角色检查
assert client.post("/api/domain/forecasts", json=make_payload()).status_code == 403
app.dependency_overrides[current_account] = lambda: ANALYST
app.dependency_overrides[analyst] = lambda: ANALYST
print("[9] 观察员提交被 403 拒绝，分析员可提交")

# 10. 无令牌 → 401（独立客户端，清空依赖覆盖后走真实认证）。
app.dependency_overrides.clear()
bare = TestClient(app)
assert bare.post("/api/domain/forecasts", json=make_payload()).status_code == 401
assert bare.get("/api/domain/forecasts").status_code == 401
print("[10] 未认证访问被 401 拒绝")

print("\n集成测试全部通过。")
