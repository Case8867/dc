"""统一时间处理：数据库存 UTC，接口输出北京时间字符串。"""

from datetime import datetime, timedelta, timezone

LOCAL_TZ = timezone(timedelta(hours=8))
MINUTE_PATTERNS = ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d')


def utcnow() -> datetime:
    """当前 UTC 时间（无时区信息，便于 SQLite/MySQL 统一存储）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ).replace(tzinfo=None)


def fmt_minute(value: datetime | None) -> str:
    return to_local(value).strftime('%Y-%m-%d %H:%M') if value else ''


def fmt_date(value: datetime | None) -> str:
    return to_local(value).strftime('%Y-%m-%d') if value else ''


def parse_local(text: str) -> datetime:
    """把小程序提交的北京时间字符串转成 UTC。"""
    from .errors import ApiError

    raw = str(text or '').strip().replace('T', ' ')
    for pattern in MINUTE_PATTERNS:
        try:
            parsed = datetime.strptime(raw, pattern)
        except ValueError:
            continue
        return parsed.replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)
    raise ApiError(400, '时间格式应为 YYYY-MM-DD HH:mm')
