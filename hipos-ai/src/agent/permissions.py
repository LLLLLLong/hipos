"""Agent 工具权限控制 —— 按 capability 能力码判定（统一权限收敛）。

工具可用性不再按「角色名 ∩ 资源名」，改为按调用主体 capability 能力码集匹配
工具声明的 resource:action（与 require_permission/require_scope 同一口径）：
capability 含精确码 / resource:* / *（或 *:*）即放行。agent_api 的受限工具集
由本字典 keys() 推导，新增工具在此声明权限即被统一过滤。
"""

# 内置工具的 resource:action 权限映射；[] = 无权限要求（所有主体可用）
BUILTIN_TOOL_PERMISSIONS: dict[str, list[str]] = {
    "calculator": [],
    "current_time": [],
    "json_parser": [],
    "knowledge_search": [],
    # 连接器动作工具 —— 需 capability 含 connector:read（与 connectors 管理面
    # require_permission(connector,read/write) 权限码语义同源）。执行层写/破坏性动作仍受
    # 动作授权闸约束（纵深双关）。
    "list_connector_actions": ["connector:read"],
    "call_connector_action": ["connector:read"],
}


def _covered(capability: list[str], perm: str) -> bool:
    """capability 是否覆盖工具所需 permission（精确 / resource:* / 超级 *、*:*）。"""
    resource, _, action = perm.partition(":")
    for cap in capability:
        if cap in ("*", "*:*") or cap == perm or (action and cap == f"{resource}:*"):
            return True
    return False


def _covers_any(capability: list[str], perms: list[str]) -> bool:
    """permissions 列表任一被覆盖即满足（沿用旧 OR 语义，单权限工具为主）。"""
    return any(_covered(capability, p) for p in perms)


class ToolPermissionValidator:
    """基于 capability 能力码过滤可用的 Agent 工具。"""

    def __init__(self, capability: list[str] | None = None):
        """初始化工具权限验证器。

        Args:
            capability: 当前主体的能力码集（JWT=角色码 / 凭证=声明∩owner 或声明集）。
        """
        self.capability = capability or []

    def check(self, tool_name: str, permissions: list[str] | None) -> None:
        """检查当前主体是否有权使用指定工具；无权限要求工具一律放行。

        permissions 形如 ["resource:action", ...]，capability 覆盖任一声明即有权；
        否则抛 PermissionError（工具级权限委派）。

        Raises:
            PermissionError: 能力码集不覆盖工具所需权限时。
        """
        if permissions and not _covers_any(self.capability, permissions):
            raise PermissionError(
                f"工具 {tool_name} 需要权限：{', '.join(sorted(permissions))}"
            )

    def filter_tool_names(self, permission_map: dict[str, list[str]]) -> list[str]:
        """返回当前主体有权使用的工具名列表（无权限要求 / 能力覆盖任一声明）。"""
        return [
            name
            for name, perms in permission_map.items()
            if not perms or _covers_any(self.capability, perms)
        ]


def build_tool_policy(capability: list[str]) -> tuple[ToolPermissionValidator, list[str] | None]:
    """构造工具权限验证器 + ReAct 受限工具集。

    ReActAgent.allowed_tools 语义：None=全部工具，[]=无工具。
    全量权限→None（后续新增工具自动放行）；子集→受限列表；零权限→[]（杜绝越权）。
    全量集合从 BUILTIN_TOOL_PERMISSIONS.keys() 推导，与权限声明保持单一事实来源。
    """
    validator = ToolPermissionValidator(capability=capability)
    allowed = validator.filter_tool_names(BUILTIN_TOOL_PERMISSIONS)
    all_builtin = set(BUILTIN_TOOL_PERMISSIONS.keys())
    restricted = None if set(allowed) == all_builtin else allowed
    return validator, restricted
