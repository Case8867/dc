"""进程内滑动窗口限流。单实例生效；多实例部署需替换为共享存储。"""

import time
from collections import defaultdict, deque
from threading import Lock

from .errors import ApiError

_windows: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def check(key: str, limit: int, window_seconds: int = 60) -> None:
    now = time.monotonic()
    with _lock:
        bucket = _windows[key]
        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            raise ApiError(429, '操作过于频繁，请稍后再试')
        bucket.append(now)


def reset() -> None:
    with _lock:
        _windows.clear()


def scoped(scope: str, identity: str) -> str:
    return f'{scope}:{identity}'
