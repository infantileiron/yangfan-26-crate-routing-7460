"""整班回筐预计：按片区分层估计三条线的整班筐数。

背景
----
开班前三张片区交接单给出整班回筐总量，领班需要据此排洗筐与锁扣工位。
抽检按片区进行，各片区抽检比例不同，早晚班对调比例而回筐构成不变。

老办法用全仓统一的放大倍率（同一套分线判断），既不区分片区抽样率，
又让小片区的少量抽检直接放大成整班预计，导致预计忽高忽低：
洗筐工位被排满、锁扣台空等。

本模块的估计分三步：

1. 分层：每个片区独立统计三条线的抽检计数与抽检量；
2. 收缩：片区线占比向全仓（三片共用的分线判断）经验占比做经验贝叶斯收缩，
   抽检越少的片区收缩越强，小片区不再因几筐抽检而大幅摆动；
3. 配平：收缩后的占比乘以片区整班总量，再用最大余数法取整，
   保证各片区、三条线的预计筐数之和与交接单总量分毫不差。

整个模块只依赖标准库，5,000 筐在毫秒级完成，内存占用线性且很低。
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter

# 三条产线，顺序同时用于对外输出与确定性排序。
LANES = ("先清洗", "锁扣返修", "可叠放")
AREAS = ("A", "B", "C")
SHIFTS = ("早班", "晚班")

# 经验贝叶斯先验强度：等效于 24 个虚拟抽检筐摊到三条线。
# 小片区（抽检几十筐）收缩明显，大片区（抽检上千筐）几乎保留自身估计。
PRIOR_STRENGTH = 24.0


class ForecastError(ValueError):
    """输入口径不成立或三片区材料不齐时抛出，调用方据此保留旧版预计。"""


def _coerce_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ForecastError(f"「{field}」必须为整数。")
    return value


def normalize_payload(payload: dict) -> dict:
    """校验并规整一次整班预计的输入。

    入参结构::

        {
          "shift_date": "2026-12-08", "shift": "早班",
          "areas": [
            {"area": "A", "shift_total": 9000, "sample_rate": 0.12,
             "sampled": [{"sample_id": "A-0001", "lane": "先清洗"}, ...]},
            ...
          ]
        }

    同一 ``sample_id`` 重复上传只计一次（幂等去重）。
    """
    if not isinstance(payload, dict):
        raise ForecastError("请求体必须是 JSON 对象。")
    shift = payload.get("shift")
    if shift not in SHIFTS:
        raise ForecastError(f"「shift」必须是 {' / '.join(SHIFTS)} 之一。")
    shift_date = payload.get("shift_date")
    if not isinstance(shift_date, str) or not shift_date.strip():
        raise ForecastError("「shift_date」不能为空。")
    shift_date = shift_date.strip()

    raw_areas = payload.get("areas")
    if not isinstance(raw_areas, list) or not raw_areas:
        raise ForecastError("「areas」必须是非空数组。")
    seen_areas = set()
    areas = []
    total_sampled = 0
    for item in raw_areas:
        if not isinstance(item, dict):
            raise ForecastError("片区材料必须是对象。")
        area = item.get("area")
        if area not in AREAS:
            raise ForecastError(f"片区编号必须是 {' / '.join(AREAS)} 之一。")
        if area in seen_areas:
            raise ForecastError(f"片区 {area} 的材料重复提交。")
        seen_areas.add(area)
        shift_total = _coerce_int(item.get("shift_total"), "shift_total")
        if shift_total <= 0:
            raise ForecastError(f"片区 {area} 的整班回筐总量必须为正数。")
        rate = item.get("sample_rate")
        if not isinstance(rate, (int, float)) or isinstance(rate, bool) or not math.isfinite(rate) \
                or not 0.0 < rate <= 1.0:
            raise ForecastError(f"片区 {area} 的抽检比例必须在 (0, 1] 区间。")
        sampled = item.get("sampled")
        if not isinstance(sampled, list) or not sampled:
            raise ForecastError(f"片区 {area} 缺少抽检筐材料。")
        counts = Counter()
        basket_ids = set()
        duplicate_baskets = 0
        for basket in sampled:
            if not isinstance(basket, dict):
                raise ForecastError(f"片区 {area} 的抽检筐必须是对象。")
            basket_id = basket.get("sample_id")
            if not isinstance(basket_id, str) or not basket_id.strip():
                raise ForecastError(f"片区 {area} 存在缺少 sample_id 的抽检筐。")
            basket_id = basket_id.strip()
            lane = basket.get("lane")
            if lane not in LANES:
                raise ForecastError(f"片区 {area} 的抽检筐 {basket_id} 分线必须是 {' / '.join(LANES)}。")
            # 重试 / 重复上传：同一抽检筐不重复计入。
            if basket_id in basket_ids:
                duplicate_baskets += 1
                continue
            basket_ids.add(basket_id)
            counts[lane] += 1
        if not basket_ids:
            raise ForecastError(f"片区 {area} 去重后没有有效抽检筐。")
        total_sampled += len(basket_ids)
        areas.append({
            "area": area,
            "shift_total": shift_total,
            "sample_rate": float(rate),
            "sample_size": len(basket_ids),
            "counts": {lane: counts.get(lane, 0) for lane in LANES},
            "duplicate_baskets": duplicate_baskets,
        })
    if total_sampled > 5000:
        raise ForecastError("一次整班预计的抽检筐不能超过 5,000 个。")
    # 三片区材料不齐不出新版。
    missing = [area for area in AREAS if area not in seen_areas]
    if missing:
        raise ForecastError(f"三片区材料不齐，缺少 {' / '.join(missing)} 片区，保留旧版预计。")
    return {"shift_date": shift_date, "shift": shift, "areas": areas}


def fingerprint(normalized: dict) -> str:
    """规整输入的稳定指纹：相同材料（含顺序无关的抽检筐）得到同一哈希。"""
    canonical = {
        "shift_date": normalized["shift_date"],
        "shift": normalized["shift"],
        "areas": [
            {
                "area": area["area"],
                "shift_total": area["shift_total"],
                "sample_rate": area["sample_rate"],
                # 抽检筐已去重；对计数排序无关，直接用计数即可稳定标识材料。
                "counts": area["counts"],
                "sample_size": area["sample_size"],
            }
            for area in normalized["areas"]
        ],
    }
    body = json.dumps(canonical, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _largest_remainder(weights: list[float], total: int) -> list[int]:
    """把整数 ``total`` 按权重配平，和恒等于 ``total``（最大余数法）。"""
    weight_sum = sum(weights)
    if weight_sum <= 0:
        weights = [1.0] * len(weights)
        weight_sum = float(len(weights))
    raw = [total * weight / weight_sum for weight in weights]
    floors = [int(math.floor(value)) for value in raw]
    remainder = total - sum(floors)
    # 余数最大的先补 1；同余数按线序兜底，保证结果确定。
    order = sorted(range(len(weights)), key=lambda idx: (-(raw[idx] - floors[idx]), idx))
    result = floors[:]
    for idx in order[:remainder]:
        result[idx] += 1
    return result


def build_forecast(payload: dict) -> dict:
    """校验输入并计算三条线的整班预计筐数（便捷入口，内部先规整再计算）。"""
    return forecast_from_normalized(normalize_payload(payload))


def forecast_from_normalized(data: dict) -> dict:
    """根据已规整输入计算预计，供服务层复用同一份规整结果（避免重复校验）。

    返回结构包含：
    - ``lane_totals``：三条线整班预计（领班排产直接使用）；
    - ``areas``：各片区收缩后占比、线预计与抽检诊断；
    - ``grand_total``：预计总量，恒等于三片交接单总量之和；
    - ``diagnostics``：去重筐数、收缩权重等可解释指标。
    """
    areas = data["areas"]
    grand_total = sum(area["shift_total"] for area in areas)

    # 各片区自身的抽检线占比。
    raw_share = {
        area["area"]: {lane: area["counts"][lane] / area["sample_size"] for lane in LANES}
        for area in areas
    }
    # 全仓经验占比（收缩锚点）：按各片区整班总量加权片区抽检占比。
    # 不能直接用三片抽检计数池化——那样高抽样率片区会被过度代表，
    # 早晚班对调抽样率时锚点随之漂移。按总量加权对抽样率不敏感且无偏。
    global_share = {
        lane: sum(area["shift_total"] / grand_total * raw_share[area["area"]][lane] for area in areas)
        for lane in LANES
    }

    lane_totals = {lane: 0 for lane in LANES}
    area_views = []
    for area in areas:
        size = area["sample_size"]
        counts = area["counts"]
        # 经验贝叶斯（Beta-二项共轭）收缩：
        # 抽检 n 筐时自身权重 n/(n+κ)，先验权重 κ/(n+κ)，κ=PRIOR_STRENGTH。
        own_weight = size / (size + PRIOR_STRENGTH)
        prior_weight = PRIOR_STRENGTH / (size + PRIOR_STRENGTH)
        shares = {
            lane: own_weight * (counts[lane] / size) + prior_weight * global_share[lane]
            for lane in LANES
        }
        allocated = _largest_remainder([shares[lane] for lane in LANES], area["shift_total"])
        for lane, value in zip(LANES, allocated):
            lane_totals[lane] += value
        area_views.append({
            "area": area["area"],
            "shift_total": area["shift_total"],
            "sample_rate": round(area["sample_rate"], 6),
            "sample_size": size,
            "duplicate_baskets": area["duplicate_baskets"],
            "raw_counts": counts,
            "raw_share": {lane: round(counts[lane] / size, 6) for lane in LANES},
            "shrink_weight": round(own_weight, 6),
            "prior_weight": round(prior_weight, 6),
            "estimated_share": {lane: round(shares[lane], 6) for lane in LANES},
            "lane_forecast": {lane: value for lane, value in zip(LANES, allocated)},
        })

    # 整数配平后各片区之和已等于总量；防御性校正一次浮点口径。
    if sum(lane_totals.values()) != grand_total:
        diff = grand_total - sum(lane_totals.values())
        target = max(LANES, key=lambda lane: lane_totals[lane])
        lane_totals[target] += diff

    return {
        "schema_version": 1,
        "shift_date": data["shift_date"],
        "shift": data["shift"],
        "lanes": list(LANES),
        "areas": area_views,
        "lane_totals": lane_totals,
        "grand_total": grand_total,
        "diagnostics": {
            "sampled_baskets": sum(area["sample_size"] for area in areas),
            "duplicate_baskets": sum(area["duplicate_baskets"] for area in areas),
            "prior_strength": PRIOR_STRENGTH,
            "global_share": {lane: round(global_share[lane], 6) for lane in LANES},
            "method": "分层占比 + 经验贝叶斯收缩 + 最大余数法整数配平",
        },
    }
