"""整班回筐预计的版本化服务。

事务边界保证「失败保留旧版完整预计」：
输入校验与全部计算都在打开写事务之前完成，只有成功才写入新版本；
任何 ForecastError 都在写库之前抛出，已有版本一行都不会被改动。
"""
import logging

from fastapi import HTTPException
from sqlalchemy import func, select

from src.business.forecast import (
    ForecastError, fingerprint, forecast_from_normalized, normalize_payload,
)
from src.config.settings import Session
from src.models.forecast import Forecast
from src.schemas.resources import utc
from src.services.audit import record

logger = logging.getLogger(__name__)


def _view(item: Forecast) -> dict:
    return {
        "id": item.id,
        "shift_date": item.shift_date,
        "shift": item.shift,
        "version": item.version,
        "input_checksum": item.input_checksum,
        "actor": item.actor,
        "created_at": utc(item.created_at),
        "result": item.result,
    }


def create_version(payload: dict, actor: str) -> dict:
    # 校验与计算放在事务外只读阶段：失败时根本不打开写事务，旧版不受影响。
    try:
        normalized = normalize_payload(payload)
        result = forecast_from_normalized(normalized)
        checksum = fingerprint(normalized)
    except ForecastError as exc:
        # 材料不齐 / 口径不成立：明确拒绝，且不产生新版本。
        raise HTTPException(422, str(exc)) from exc

    with Session.begin() as db:
        # 幂等：同一班次、相同材料指纹直接返回既有版本，不重复计入。
        existing = db.scalar(
            select(Forecast)
            .where(Forecast.shift_date == normalized["shift_date"],
                   Forecast.shift == normalized["shift"],
                   Forecast.input_checksum == checksum)
            .order_by(Forecast.version.desc())
            .limit(1)
        )
        if existing is not None:
            record(db, actor, "forecast_deduplicated", existing.id)
            response = _view(existing)
            response["deduplicated"] = True
            return response

        current_max = db.scalar(
            select(func.coalesce(func.max(Forecast.version), 0)).where(
                Forecast.shift_date == normalized["shift_date"],
                Forecast.shift == normalized["shift"],
            )
        )
        item = Forecast(
            shift_date=normalized["shift_date"],
            shift=normalized["shift"],
            version=current_max + 1,
            input_checksum=checksum,
            payload=normalized,
            result=result,
            actor=actor,
        )
        db.add(item)
        db.flush()
        record(db, actor, "forecast_created", item.id)
        response = _view(item)
        response["deduplicated"] = False
        return response


def list_versions(shift_date: str | None = None, shift: str | None = None):
    with Session() as db:
        stmt = select(Forecast).order_by(Forecast.shift_date.desc(),
                                         Forecast.shift, Forecast.version.desc(), Forecast.id.desc())
        if shift_date:
            stmt = stmt.where(Forecast.shift_date == shift_date)
        if shift:
            stmt = stmt.where(Forecast.shift == shift)
        return [_view(item) for item in db.scalars(stmt)]


def latest(shift_date: str, shift: str):
    with Session() as db:
        item = db.scalar(
            select(Forecast)
            .where(Forecast.shift_date == shift_date, Forecast.shift == shift)
            .order_by(Forecast.version.desc(), Forecast.id.desc())
            .limit(1)
        )
        if item is None:
            raise HTTPException(404, "该班次还没有整班预计版本。")
        return _view(item)


def get_version(version_id: str):
    with Session() as db:
        item = db.get(Forecast, version_id)
        if item is None:
            raise HTTPException(404, "整班预计版本不存在。")
        return _view(item)
