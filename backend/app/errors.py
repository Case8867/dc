"""接口错误模型。响应体固定为 {code, message, data}，成功时 code 为 0。"""


class ApiError(Exception):
    def __init__(self, status_code: int, message: str, code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.code = code if code is not None else status_code


def bad_request(message: str) -> ApiError:
    return ApiError(400, message)


def unauthorized(message: str = '请先登录后重试') -> ApiError:
    return ApiError(401, message)


def forbidden(message: str = '没有此操作的权限') -> ApiError:
    return ApiError(403, message)


def not_found(message: str = '资源不存在') -> ApiError:
    return ApiError(404, message)


def conflict(message: str) -> ApiError:
    return ApiError(409, message)


def unavailable(message: str) -> ApiError:
    return ApiError(503, message)
