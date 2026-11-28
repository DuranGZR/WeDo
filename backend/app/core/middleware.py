import re
import secrets
from uuid import uuid4

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        raw_id = request.headers.get("X-Request-ID", "")
        request_id = raw_id if _REQUEST_ID_RE.fullmatch(raw_id) else str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        nonce = secrets.token_urlsafe(16)
        request.state.csp_nonce = nonce
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if settings.environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        if "Content-Security-Policy" not in response.headers:
            content_type = response.headers.get("content-type", "")
            is_dev_docs = settings.environment != "production" and request.url.path in {
                "/docs",
                "/redoc",
            }
            if content_type.startswith("text/html") and not is_dev_docs:
                response.headers["Content-Security-Policy"] = (
                    "default-src 'none'; "
                    f"script-src 'nonce-{nonce}'; "
                    f"style-src 'nonce-{nonce}'; "
                    "connect-src 'self'; "
                    "form-action 'self'; "
                    "base-uri 'none'; "
                    "frame-ancestors 'none'"
                )
            elif not is_dev_docs:
                response.headers["Content-Security-Policy"] = (
                    "default-src 'none'; frame-ancestors 'none'"
                )
        return response


def register_middlewares(application: FastAPI) -> None:
    application.add_middleware(RequestIdMiddleware)


def register_security_headers(application: FastAPI) -> None:
    application.add_middleware(SecurityHeadersMiddleware)
