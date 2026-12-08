from fastapi import APIRouter, Depends

from src.routes.dependencies import analyst
from src.schemas.requests import ForecastRequest
from src.services import forecasts

router = APIRouter()


@router.post("/domain/forecasts", summary="提交整班回筐预计（版本化、幂等）", status_code=201)
def submit_forecast(body: ForecastRequest, account=Depends(analyst)):
    return forecasts.create_version(body.model_dump(), account.email)


@router.get("/domain/forecasts", summary="整班预计版本列表")
def list_forecasts(shift_date: str | None = None, shift: str | None = None):
    return forecasts.list_versions(shift_date, shift)


@router.get("/domain/forecasts/latest", summary="某班次最新整班预计")
def latest_forecast(shift_date: str, shift: str):
    return forecasts.latest(shift_date, shift)


@router.get("/domain/forecasts/{version_id}", summary="读取指定整班预计版本")
def get_forecast(version_id: str):
    return forecasts.get_version(version_id)
