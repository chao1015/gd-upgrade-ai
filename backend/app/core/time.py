from datetime import datetime, timezone


def now_utc() -> datetime:
    """全库统一用带时区的 UTC 时间，展示层再转本地。"""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
