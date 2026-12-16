"""One reply shape for every API response.

Success: {"success": true, "message": "...", "data": ...}
Error:   {"success": false, "error_code": "...", "message": "...", "retry_after": 20?}
"""
import json
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("bitezy")

ERROR_CODES = {
    400: "BAD_REQUEST", 401: "UNAUTHENTICATED", 403: "FORBIDDEN", 404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED", 409: "CONFLICT", 413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE", 422: "VALIDATION_ERROR", 423: "LOCKED",
    429: "RATE_LIMITED", 503: "SERVICE_UNAVAILABLE",
}


class ApiError(HTTPException):
    """An error with our own error_code, e.g. ApiError(429, "OTP_COOLDOWN", "Please wait.", retry_after=20)."""

    def __init__(self, status_code: int, error_code: str, message: str, retry_after: int | None = None):
        headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
        super().__init__(status_code=status_code, detail=message, headers=headers)
        self.error_code = error_code
        self.retry_after = retry_after


def ok(data=None, message: str = "OK") -> dict:
    return {"success": True, "message": message, "data": data}


def error_body(error_code: str, message: str, retry_after: int | None = None, details=None) -> dict:
    body = {"success": False, "error_code": error_code, "message": message}
    if retry_after is not None:
        body["retry_after"] = retry_after
    if details:
        body["details"] = details
    return body


class EnvelopeRoute(APIRoute):
    """Wraps plain successful JSON replies in the standard success shape, keeping cookies and status codes."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def wrapped(request: Request):
            response = await handler(request)
            if not (isinstance(response, JSONResponse) and 200 <= response.status_code < 300):
                return response
            body = json.loads(response.body or b"null")
            if isinstance(body, dict) and "success" in body:
                return response
            wrapped_response = JSONResponse(ok(body), status_code=response.status_code)
            for name, value in response.raw_headers:
                if name.lower() not in (b"content-length", b"content-type"):
                    wrapped_response.raw_headers.append((name, value))
            return wrapped_response

        return wrapped


async def _http_error(request: Request, exc: StarletteHTTPException):
    code = getattr(exc, "error_code", None) or ERROR_CODES.get(exc.status_code, "ERROR")
    message = exc.detail if isinstance(exc.detail, str) else "The request could not be completed."
    return JSONResponse(error_body(code, message, getattr(exc, "retry_after", None)),
                        status_code=exc.status_code, headers=getattr(exc, "headers", None))


async def _validation_error(request: Request, exc: RequestValidationError):
    details = [{"field": ".".join(str(p) for p in err.get("loc", [])[1:]) or "body", "reason": err.get("msg", "Invalid value")}
               for err in exc.errors()]
    return JSONResponse(error_body("VALIDATION_ERROR", "Some fields are missing or invalid.", details=details), status_code=422)


async def _unexpected_error(request: Request, exc: Exception):
    # Never send stack traces or database errors to the client.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(error_body("INTERNAL_ERROR", "Something went wrong. Please try again."), status_code=500)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unexpected_error)
