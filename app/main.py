"""FastAPI 实例、会话中间件、日志、异常处理与启动初始化。"""
from __future__ import annotations

import logging
import os
import socket
import time
from contextlib import asynccontextmanager
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.templating import Jinja2Templates

from . import auth, config, db, web
from .processing import worker
from .routers import auth as auth_api
from .routers import bids, files, kb, pages, scorecards, search, users

log = logging.getLogger("kb")
STATIC_DIR = Path(__file__).resolve().parent / "static"

STATUS_CODES = {
    400: ("bad_request", "请求参数有误"),
    401: ("unauthenticated", "请先登录"),
    403: ("forbidden", "无权限"),
    404: ("not_found", "未找到"),
    409: ("duplicate", "记录重复"),
    413: ("file_too_large", "文件过大"),
    415: ("unsupported_type", "不支持的文件类型"),
    422: ("validation_failed", "字段校验失败"),
    500: ("server_error", "服务器内部错误"),
    503: ("embed_unavailable", "嵌入服务不可用"),
}


def setup_logging() -> None:
    config.logs_dir().mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if any(isinstance(handler, TimedRotatingFileHandler) for handler in root.handlers):
        return
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    file_handler = TimedRotatingFileHandler(
        config.logs_dir() / "app.log", when="midnight", backupCount=30, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)
    logging.getLogger("jieba").setLevel(logging.WARNING)


def lan_ip() -> str:
    """打印局域网访问地址：UDP connect 不发送任何数据，仅取本机出口地址。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_dirs()
    conn = db.connect()
    try:
        db.init_db(conn)
        password = db.ensure_admin(conn)
        if password:
            username = "admin" if not __import__("os").environ.get("KB_ADMIN_USERNAME") else __import__("os").environ["KB_ADMIN_USERNAME"]
            banner = (
                "\n" + "=" * 62
                + f"\n首次启动：已创建管理员账号\n  用户名：{username}\n  初始密码：{password}\n"
                + "  请登录后立即在「管理」中修改密码，并创建投标专员与只读账号。\n"
                + "=" * 62
            )
            print(banner, flush=True)
            log.warning("首次启动已创建管理员 %s，初始密码只打印一次", username)
        db.reset_running_jobs(conn)
    finally:
        conn.close()
    if not os.environ.get("KB_DISABLE_WORKER"):
        worker.start()
    log.info("服务启动：http://%s:%s/", lan_ip(), config.KB_PORT)
    yield
    if not os.environ.get("KB_DISABLE_WORKER"):
        worker.stop()

class SessionMiddleware(BaseHTTPMiddleware):
    """解析 cookie 会话，把用户与 CSRF 令牌放进 request.state。"""

    async def dispatch(self, request: Request, call_next):
        conn = db.connect()
        request.state.db = conn
        request.state.user = None
        request.state.csrf_token = None
        try:
            token = request.cookies.get(config.SESSION_COOKIE)
            if token:
                info = auth.load_session(conn, token)
                if info:
                    request.state.user = info["user"]
                    request.state.csrf_token = info["csrf_token"]
            return await call_next(request)
        finally:
            conn.close()


class RequestLogMiddleware(BaseHTTPMiddleware):
    """记录请求路径、用户与耗时，不记录请求正文。"""

    async def dispatch(self, request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        duration = (time.time() - start) * 1000
        user = getattr(request.state, "user", None)
        if request.url.path != "/static/style.css":
            log.info(
                "%s %s user=%s status=%s %.0fms",
                request.method,
                request.url.path,
                user["username"] if user else "-",
                response.status_code,
                duration,
            )
        return response


def _error_page(request: Request, code: int, error_code: str, message: str,
                status_code: int | None = None, hint: str | None = None):
    titles = {
        "unauthenticated": "需要登录",
        "forbidden": "无权限",
        "csrf_invalid": "表单令牌失效",
        "not_found": "未找到",
        "file_too_large": "文件过大",
        "unsupported_type": "不支持的文件类型",
        "validation_failed": "字段校验失败",
        "embed_unavailable": "嵌入服务不可用",
    }
    return web.render(
        request,
        "error.html",
        {
            "code": code,
            "title": titles.get(error_code, "出错了"),
            "message": message,
            "hint": hint,
        },
        status_code=status_code or code,
    )


def create_app() -> FastAPI:
    config.ensure_dirs()
    setup_logging()
    app = FastAPI(
        title="投标知识库平台",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(SessionMiddleware)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # kb 路由含 /api/{entity_key} 通配路径，必须最后注册，否则会吞掉 /api/users、/api/audit 等具体路径
    for router in (pages.router, auth_api.router, bids.router, scorecards.router,
                   files.router, search.router, users.router, kb.router):
        app.include_router(router)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        detail = exc.detail
        fields = None
        if isinstance(detail, dict):
            error_code = detail.get("code", "error")
            fields = detail.get("fields")
            message = "；".join(fields.values()) if isinstance(fields, dict) else str(error_code)
        elif isinstance(detail, str):
            error_code = detail
            message = STATUS_CODES.get(exc.status_code, ("", detail))[1] if detail in {
                code for code, _ in STATUS_CODES.values()
            } else detail
        else:
            error_code = STATUS_CODES.get(exc.status_code, ("error", "出错了"))[0]
            message = STATUS_CODES.get(exc.status_code, ("error", "出错了"))[1]

        if error_code not in {
            "unauthenticated", "forbidden", "csrf_invalid", "not_found", "file_too_large",
            "unsupported_type", "validation_failed", "duplicate", "embed_unavailable",
            "not_found", "has_scores", "score_conflict", "referenced", "primary_exists",
            "task_active", "draft_locked", "draft_not_approved", "unconfirmed_requirements",
            "missing_source", "conflict_unresolved", "generate_unavailable",
        }:
            error_code = STATUS_CODES.get(exc.status_code, (error_code, message))[0]
        if error_code in ("unauthenticated", "forbidden", "not_found", "file_too_large",
                          "unsupported_type", "validation_failed"):
            message = STATUS_CODES[{"unauthenticated": 401, "forbidden": 403, "not_found": 404,
                                    "file_too_large": 413, "unsupported_type": 415,
                                    "validation_failed": 422}[error_code]][1]
        if error_code == "csrf_invalid":
            message = "CSRF 令牌缺失或不匹配，请刷新页面后重试"
        elif isinstance(detail, dict) and detail.get("message"):
            message = detail["message"]

        if request.url.path.startswith("/api"):
            error = {"code": error_code, "fields": fields}
            if isinstance(detail, dict):
                if detail.get("impact") is not None:
                    error["impact"] = detail["impact"]
                if detail.get("message"):
                    error["message"] = detail["message"]
            return JSONResponse(
                status_code=exc.status_code,
                content={"error": error},
                headers=getattr(exc, "headers", None),
            )
        if exc.status_code == 401:
            return RedirectResponse("/login", status_code=302)
        if error_code == "csrf_invalid":
            return _error_page(request, exc.status_code, error_code, message,
                               hint="刷新页面后重试")
        return _error_page(request, exc.status_code, error_code, message)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        fields: dict[str, str] = {}
        for error in exc.errors():
            location = ".".join(str(item) for item in error.get("loc", []) if item != "body")
            fields[location or "request"] = error.get("msg", "参数不合法")
        if request.url.path.startswith("/api"):
            return JSONResponse(
                status_code=422,
                content={"error": {"code": "validation_failed", "fields": fields}},
            )
        return _error_page(request, 422, "validation_failed", "；".join(fields.values()))

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        log.exception("未处理异常：%s %s", request.method, request.url.path)
        if request.url.path.startswith("/api"):
            return JSONResponse(
                status_code=500, content={"error": {"code": "server_error", "fields": None}}
            )
        return _error_page(request, 500, "server_error", "服务器内部错误，请查看日志")

    return app


app = create_app()
