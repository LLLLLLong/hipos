"""凭证 scope 更新请求（API Key / Agent Service Account 共用，scope 可编辑）。"""

from pydantic import BaseModel


class ScopesUpdate(BaseModel):
    """更新凭证权限范围 —— 逗号分隔 `*` 或 `resource:action`。

    与 ApiKeyCreate/ServiceAccountCreate.scopes 同格式；格式合法性由
    deps.validate_scopes 校验（schema 不重复实现），越权面由端点各自校验
    （API Key 归属 / SA 的 owner 权限范围）。
    """

    scopes: str
