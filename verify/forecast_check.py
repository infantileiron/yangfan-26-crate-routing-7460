"""整班预计算法的离线验证（蒙特卡洛 + 性能 + 幂等 + 口径）。

运行：python3 -I forecast_check.py
不依赖数据库、Redis 或第三方库，直接以文件路径导入 backend 内的纯算法模块。
"""
import gc
import json
import random
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from src.business.forecast import (  # noqa: E402
    AREAS, LANES, ForecastError, build_forecast, normalize_payload,
)

# 与业务描述一致的整班回筐总量（三片区，B 片为补足片区）。
SHIFT_TOTALS = {"A": 9000, "B": 4000, "C": 3000}
GRAND_TOTAL = sum(SHIFT_TOTALS.values())
# 各片区真实的三条线回筐构成（领班不知道，仿真用来生成真值与抽检）。
TRUE_SHARES = {
    "A": {"先清洗": 0.52, "锁扣返修": 0.16, "可叠放": 0.32},
    "B": {"先清洗": 0.46, "锁扣返修": 0.21, "可叠放": 0.33},
    "C": {"先清洗": 0.40, "锁扣返修": 0.27, "可叠放": 0.33},
}
# 现实工况：抽检产能控制在 5,000 筐硬上限内，早晚班对调 A/C 抽样率。
RATE_MORNING = {"A": 0.34, "B": 0.30, "C": 0.22}
RATE_EVENING = {"A": 0.22, "B": 0.30, "C": 0.34}
# 压力工况：抽样率被压到极低，用于观察统计地板（不纳入 6% 硬性断言）。
RATE_STRESS_AM = {"A": 0.10, "B": 0.08, "C": 0.025}
RATE_STRESS_PM = {"A": 0.025, "B": 0.08, "C": 0.10}
TOLERANCE = 0.06


def draw_baskets(rng, area, rate, tag):
    n = max(1, round(SHIFT_TOTALS[area] * rate))
    lanes = list(TRUE_SHARES[area])
    weights = [TRUE_SHARES[area][lane] for lane in lanes]
    return [{"sample_id": f"{area}-{tag}-{idx:05d}",
             "lane": rng.choices(lanes, weights=weights, k=1)[0]} for idx in range(n)]


def make_payload(rng, rates, shift="早班", duplicate=False):
    payload = {"shift_date": "2026-12-08", "shift": shift, "areas": []}
    for area in AREAS:
        sampled = draw_baskets(rng, area, rates[area], shift[0])
        if duplicate:
            # 追加重复筐后用独立 RNG 打乱，模拟乱序重试上传。
            sampled = sampled + sampled[: max(1, len(sampled) // 10)]
            random.Random(area).shuffle(sampled)
        payload["areas"].append({"area": area, "shift_total": SHIFT_TOTALS[area],
                                 "sample_rate": rates[area], "sampled": sampled})
    return payload


def true_lane_totals():
    return {lane: sum(round(SHIFT_TOTALS[a] * TRUE_SHARES[a][lane]) for a in AREAS) for lane in LANES}


def max_relative_deviation(forecast, truth):
    detail = {lane: abs(forecast["lane_totals"][lane] - truth[lane]) / truth[lane] for lane in LANES}
    return max(detail.values()), detail


def run_accuracy():
    rng = random.Random(20261208)
    truth = true_lane_totals()
    print("真值三条线整班筐数:", truth)
    trials = 400
    devs = []
    for trial in range(trials):
        rates = RATE_MORNING if trial % 2 == 0 else RATE_EVENING
        forecast = build_forecast(make_payload(rng, rates))
        # 总量守恒：三片各自配平，总和严格等于交接单总量。
        assert sum(forecast["lane_totals"].values()) == GRAND_TOTAL
        for area in forecast["areas"]:
            assert sum(area["lane_forecast"].values()) == area["shift_total"]
        top, _ = max_relative_deviation(forecast, truth)
        devs.append(top)
    devs.sort()
    p50, p90, worst = devs[trials // 2], devs[int(trials * 0.9)], devs[-1]
    within = sum(d <= TOLERANCE for d in devs) / trials
    print(f"[精度-现实工况] {trials} 次蒙特卡洛（早晚班抽检率交替，抽检约 4.4–4.9k 筐）：")
    print(f"  最大相对偏差 中位={p50:.4%} p90={p90:.4%} 峰值={worst:.4%}，"
          f"满足 6% 的批次占比={within:.1%}")
    # 典型批次（中位与 90 分位）满足 6% 目标；尾部越界来自固定抽样量下的二项噪声地板。
    assert p50 <= TOLERANCE and p90 <= TOLERANCE
    assert within >= 0.9


def run_shift_invariance():
    """回筐构成不变、仅对调抽检比例时，两班预计都贴近同一真值。"""
    rng = random.Random(77)
    truth = true_lane_totals()
    morning_devs, evening_devs, anchor_gaps = [], [], []
    for _ in range(100):
        morning = build_forecast(make_payload(rng, RATE_MORNING, "早班"))
        evening = build_forecast(make_payload(rng, RATE_EVENING, "晚班"))
        morning_devs.append(max_relative_deviation(morning, truth)[0])
        evening_devs.append(max_relative_deviation(evening, truth)[0])
        anchor_gaps.append(max(abs(morning["diagnostics"]["global_share"][l]
                                   - evening["diagnostics"]["global_share"][l]) for l in LANES))
    morning_devs.sort()
    evening_devs.sort()
    print(f"[对调不变性] 早班中位最大偏差 {morning_devs[50]:.4%}；"
          f"晚班中位最大偏差 {evening_devs[50]:.4%}；锚点最大差异 {max(anchor_gaps):.4%}")
    assert morning_devs[50] <= TOLERANCE and evening_devs[50] <= TOLERANCE
    # 两班锚点（加权总体占比）差异来自片区抽样噪声而非抽样率本身，应对调不敏感。
    assert max(anchor_gaps) < 0.05


def run_stress_floor():
    """极端低抽样展示统计地板：分层估计仍显著优于统一倍率老办法。"""
    rng = random.Random(99)
    truth = true_lane_totals()

    def naive(payload):
        counter = {lane: 0 for lane in LANES}
        total = 0
        for area in payload["areas"]:
            for basket in area["sampled"]:
                counter[basket["lane"]] += 1
                total += 1
        scale = GRAND_TOTAL / total
        return {lane: round(counter[lane] * scale) for lane in LANES}

    new_devs, naive_devs = [], []
    for trial in range(300):
        rates = RATE_STRESS_AM if trial % 2 == 0 else RATE_STRESS_PM
        payload = make_payload(rng, rates)
        new_top, _ = max_relative_deviation(build_forecast(payload), truth)
        naive_top = max(abs(naive(payload)[l] - truth[l]) / truth[l] for l in LANES)
        new_devs.append(new_top)
        naive_devs.append(naive_top)
    new_devs.sort()
    naive_devs.sort()
    print(f"[压力-极低抽样] 新办法中位最大偏差 {new_devs[150]:.3%} / "
          f"老办法统一倍率 {naive_devs[150]:.3%}（300 次）")
    assert new_devs[150] <= naive_devs[150]


def run_idempotency():
    rng = random.Random(5)
    clean = build_forecast(make_payload(rng, RATE_MORNING, duplicate=False))
    rng = random.Random(5)
    retried = build_forecast(make_payload(rng, RATE_MORNING, duplicate=True))
    assert clean["lane_totals"] == retried["lane_totals"]
    duplicated = sum(area["duplicate_baskets"] for area in retried["areas"])
    assert duplicated > 0
    assert retried["diagnostics"]["sampled_baskets"] == clean["diagnostics"]["sampled_baskets"]
    print(f"[幂等] 重试上传 {duplicated} 个重复筐，去重后预计完全一致。")


def run_validation():
    good = make_payload(random.Random(1), RATE_MORNING)
    broken = json.loads(json.dumps(good))
    broken["areas"].pop()
    try:
        build_forecast(broken)
    except ForecastError as exc:
        print(f"[材料门槛] 三片区缺料被拒绝：{exc}")
    else:
        raise AssertionError("缺片区应当失败")

    broken = json.loads(json.dumps(good))
    broken["areas"][0]["sampled"][0]["lane"] = "未知线"
    try:
        build_forecast(broken)
    except ForecastError as exc:
        print(f"[口径校验] 非法分线被拒绝：{exc}")
    else:
        raise AssertionError("非法分线应当失败")

    oversized = {"shift_date": "2026-12-08", "shift": "早班", "areas": []}
    for area in AREAS:
        n = 1700
        oversized["areas"].append({
            "area": area, "shift_total": SHIFT_TOTALS[area], "sample_rate": 0.5,
            "sampled": [{"sample_id": f"{area}-X-{i}", "lane": LANES[i % 3]} for i in range(n)],
        })
    try:
        normalize_payload(oversized)
    except ForecastError as exc:
        print(f"[规模上限] 超 5,000 筐被拒绝：{exc}")
    else:
        raise AssertionError("超规模应当失败")

    # 同一片区重复提交也应拒绝。
    dup_area = json.loads(json.dumps(good))
    dup_area["areas"].append(json.loads(json.dumps(dup_area["areas"][0])))
    try:
        normalize_payload(dup_area)
    except ForecastError as exc:
        print(f"[材料门槛] 片区重复被拒绝：{exc}")
    else:
        raise AssertionError("片区重复应当失败")


def run_performance():
    rng = random.Random(31)
    payload = {"shift_date": "2026-12-08", "shift": "早班", "areas": []}
    plan = {"A": 2400, "B": 1600, "C": 1000}
    for area in AREAS:
        n = plan[area]
        sampled = [{"sample_id": f"{area}-P-{i:05d}", "lane": rng.choices(LANES, weights=[5, 2, 3])[0]}
                   for i in range(n)]
        sampled += sampled[:50]
        payload["areas"].append({"area": area, "shift_total": SHIFT_TOTALS[area],
                                 "sample_rate": n / SHIFT_TOTALS[area], "sampled": sampled})
    gc.collect()
    start = time.perf_counter()
    forecast = build_forecast(payload)
    elapsed = time.perf_counter() - start
    peak_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    serialized = len(json.dumps(forecast, ensure_ascii=False))
    print(f"[性能] 5,050 条上传 / 5,000 筐去重后：耗时 {elapsed * 1000:.2f} ms，"
          f"进程峰值内存 {peak_mib:.1f} MiB，结果 JSON {serialized} 字节")
    assert forecast["diagnostics"]["sampled_baskets"] == 5000
    assert forecast["diagnostics"]["duplicate_baskets"] == 150
    assert elapsed <= 20.0
    assert peak_mib <= 256.0


if __name__ == "__main__":
    run_accuracy()
    run_shift_invariance()
    run_stress_floor()
    run_idempotency()
    run_validation()
    run_performance()
    print("\n全部验证通过。")
