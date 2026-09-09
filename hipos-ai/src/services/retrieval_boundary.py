"""检索访问边界 —— 双层可见性模型。

- 站内（JWT 登录用户）: internal，全部文档/集合可见（现状）。
- 外部（API Key / Agent SA）: 按主体隔离，仅可见 collection_access 授权集合。

不引入 tenant：外部凭证的 owner 用户本身是站内用户，语义靠 auth_method 区分，
不能只按 user.id 过滤。底层 pipeline.search 的 sources（文件名白名单）是现成
过滤机制，本模块只把「主体可见集合」解析成 sources。
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

# principal_kind 取值，与 collection_access.principal_kind / deps auth_method 对齐
PRINCIPAL_API_KEY = "api_key"
PRINCIPAL_AGENT_SA = "agent_sa"


@dataclass(frozen=True)
class RetrievalSubject:
    """检索主体 —— 统一归一站内/外部凭证，供各检索出口消费。"""

    kind: str  # internal | api_key | agent_sa
    owner_user_id: uuid.UUID | None = None
    principal_id: uuid.UUID | None = None  # api_keys.id / agent_service_accounts.id

    @property
    def is_external(self) -> bool:
        """是否外部主体（API Key / Agent SA）—— 需套白名单。"""
        return self.kind in (PRINCIPAL_API_KEY, PRINCIPAL_AGENT_SA)


class CollectionNotAuthorizedError(Exception):
    """外部主体显式检索未授权集合。

    web 端点转 403；工具/workflow 节点内转空结果（不泄露库存在性）。
    """


async def resolve_sources(
    db: AsyncSession,
    subject: RetrievalSubject,
    requested_collection: uuid.UUID | None,
) -> set[str] | None:
    """把主体可见集合解析为检索 sources（文件名白名单）。

    - internal → None（全量，现状）。
    - 外部 → 授权集合并集；显式带 requested_collection 时必须 ∈ 授权集，
      否则抛 CollectionNotAuthorizedError（由调用方按 web 403 / 工具空处理）。

    Args:
        db: 数据库会话。
        subject: 检索主体。
        requested_collection: 请求显式限定的集合 ID，None=不限（全库检索）。

    Returns:
        文件名白名单集合（外部主体无任何授权返回空集合，检索空结果）；
        None 表示全量检索（仅站内主体）。

    Raises:
        CollectionNotAuthorizedError: 外部主体请求了未授权的显式集合。
    """
    if not subject.is_external:
        return None

    from src.crud.collection_access_repository import CollectionAccessRepository
    from src.crud.document_repository import DocumentRepository

    if subject.principal_id is None:
        return set()
    repo = CollectionAccessRepository(db)
    allowed = set(
        await repo.list_collection_ids(subject.kind, subject.principal_id)
    )
    if requested_collection is not None and requested_collection not in allowed:
        raise CollectionNotAuthorizedError(str(requested_collection))
    targets = {requested_collection} if requested_collection is not None else allowed
    if not targets:
        return set()
    names = await DocumentRepository(db).list_sources_by_collections(list(targets))
    return set(names)
