from datetime import datetime

from sqlalchemy import JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class Forecast(Base):
    """整班回筐预计的一个不可变版本。

    - 同一班次 (shift_date, shift) 下每次成功提交生成新版本，version 递增；
    - input_checksum 是规整输入的指纹，相同材料重试提交命中同一版本，不重复计入；
    - 三片区材料不齐或口径不成立时不写库，旧版本完整保留。
    """

    __tablename__ = "forecasts"
    __table_args__ = (UniqueConstraint("shift_date", "shift", "version", name="uq_forecast_shift_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    shift_date: Mapped[str] = mapped_column(String(20), index=True)
    shift: Mapped[str] = mapped_column(String(10))
    version: Mapped[int]
    input_checksum: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(160))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
