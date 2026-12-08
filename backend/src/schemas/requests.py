from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints
from typing import Annotated

from src.constants.workflow import Decision

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
BasketId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
LaneName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
AreaName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4)]
ShiftDate = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Request):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Import(Request):
    name: Name
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class RunRequest(Request):
    dataset_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    label: Name
    parameter: FiniteFloat


class ReviewRequest(Request):
    decision: Decision
    samples: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=120)]], Field(max_length=500)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]


class SampledBasket(Request):
    sample_id: BasketId
    lane: LaneName


class AreaMaterial(Request):
    area: AreaName
    shift_total: Annotated[int, Field(gt=0, le=1_000_000_000)]
    sample_rate: Annotated[FiniteFloat, Field(gt=0.0, le=1.0)]
    sampled: Annotated[list[SampledBasket], Field(min_length=1, max_length=5000)]


class ForecastRequest(Request):
    """整班回筐预计提交：三片区交接单总量 + 各片区抽检筐分线结果。"""

    shift_date: ShiftDate
    shift: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10)]
    areas: Annotated[list[AreaMaterial], Field(min_length=1, max_length=12)]
