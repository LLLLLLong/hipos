"""统一响应处理。"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """请求参数校验失败处理 —— 返回 422 与字段级错误明细。

    Args:
        request: 请求对象。
        exc: FastAPI 参数校验异常。

    Returns:
        JSONResponse: 422，body 为 [{"loc", "msg", "type"}, ...]。
    """
    errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
