from datetime import datetime

from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

from app.core.time import ensure_utc


class UTCDateTime(TypeDecorator):
    """SQLite 不保存时区，用 ISO8601 字符串落库，读回即带 UTC 时区。

    统一格式后字典序等于时间序，可直接 ORDER BY。
    """

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        return ensure_utc(value).isoformat(timespec="seconds")

    def process_result_value(self, value: str | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        return datetime.fromisoformat(value)
