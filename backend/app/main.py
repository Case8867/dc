"""FastAPI 应用入口：统一响应封装、错误处理与路由注册。"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .db import create_all, get_session_factory
from .errors import ApiError
from .routers import (
    account,
    agent,
    auth,
    bindings,
    conversations,
    directory,
    guide,
    knowledge,
    location,
    messages,
    orders,
    patients,
    records,
    reminders,
)
from .seed import seed

logger = logging.getLogger('ancheng')
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')

ROUTERS = (
    auth.router,
    account.router,
    bindings.router,
    patients.router,
    orders.router,
    directory.router,
    location.router,
    records.router,
    reminders.router,
    messages.router,
    conversations.router,
    guide.router,
    agent.router,
    knowledge.router,
)


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.auto_create_schema:
            create_all()
        if settings.seed_demo_data:
            session = get_session_factory()()
            try:
                seed(session)
            finally:
                session.close()
        yield

    app = FastAPI(
        title=settings.app_name,
        version='1.0.0',
        lifespan=lifespan,
        docs_url=settings.api_prefix + '/docs',
        openapi_url=settings.api_prefix + '/openapi.json',
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=['*'],
        allow_credentials=False,
        allow_methods=['*'],
        allow_headers=['*'],
    )

    for router in ROUTERS:
        app.include_router(router, prefix=settings.api_prefix)

    @app.get('/health')
    def health() -> dict:
        return {'status': 'ok', 'service': settings.app_name}

    @app.exception_handler(ApiError)
    async def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={'code': exc.code, 'message': exc.message, 'data': None},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        field = ''
        if errors:
            location = [str(part) for part in errors[0].get('loc', []) if part not in ('body', 'query', 'path')]
            field = '.'.join(location)
        message = '请求参数不正确' + (f'：{field}' if field else '')
        return JSONResponse(status_code=400, content={'code': 400, 'message': message, 'data': None})

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception('未处理的异常: %s', type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={'code': 500, 'message': '服务暂不可用，请稍后重试', 'data': None},
        )

    return app


app = create_app()
