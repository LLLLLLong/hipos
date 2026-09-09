"""hipos CLI —— 开发者命令行工具。

安装:
    pip install -e .  (从 hipos-ai/ 目录)
使用:
    hipos status                # 检查后端健康状态
    hipos api-list              # 列出所有 API 端点
    hipos run "<prompt>"        # 运行 Agent 任务
    hipos models                # 列出可用模型
    hipos doctor                # 本地环境自检（依赖/配置/API key/迁移）
    hipos skill list            # 列出技能市场技能
    hipos skill install <id>    # 安装技能
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

API_BASE = os.environ.get("hipos_API_BASE", "http://localhost:8500/api/v1")
# 后端根地址：health / openapi.json 位于根路径（不在 /api/v1 下），从 API_BASE 派生避免双配置源
API_ROOT = API_BASE.rsplit("/api/v1", 1)[0]

CONFIG_DIR = Path.home() / ".hipos"
CONFIG_FILE = CONFIG_DIR / "config.json"


def _load_config() -> dict[str, Any]:
    """读取 ~/.hipos/config.json；文件不存在时返回空字典。"""
    if CONFIG_FILE.exists():
        # json.loads 返回 Any
        return json.loads(CONFIG_FILE.read_text())  # type: ignore[no-any-return]
    return {}


def _save_config(data: dict[str, Any]) -> None:
    """将配置写入 ~/.hipos/config.json（目录不存在时自动创建）。"""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(data, indent=2))


def _headers() -> dict[str, str]:
    """构造请求头：JSON Content-Type + 已登录时携带 Bearer token。"""
    h = {"Content-Type": "application/json"}
    cfg = _load_config()
    token = cfg.get("access_token")
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _api(
    method: str,
    path: str,
    data: dict[str, Any] | None = None,
    stream: bool = False,
    raw_headers: bool = False,
) -> Any:
    """调用 hipos API；raw_headers=True 时额外返回响应头（供登录解析 Cookie）。"""
    url = path if path.startswith(("http://", "https://")) else f"{API_BASE}{path}"
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers=_headers(), method=method)

    try:
        resp = urllib.request.urlopen(req)
        raw = resp.read().decode()
        result = json.loads(raw) if raw else None
        if raw_headers:
            return result, resp.headers
        return result
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        print(f"\033[31mAPI 错误 ({e.code}): {error_body}\033[0m", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"\033[31m连接失败: {e.reason}\033[0m", file=sys.stderr)
        print(f"  提示: 确认后端已启动 ({API_BASE})", file=sys.stderr)
        sys.exit(1)


def _print_json(obj: Any) -> None:
    """以缩进格式打印 JSON（ensure_ascii=False，中文不转义）。"""
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_status() -> None:
    """检查后端健康。"""
    try:
        resp = _api("GET", f"{API_ROOT}/health")
        print("\033[32m✓ 后端运行中\033[0m")
        _print_json(resp)
    except SystemExit:
        print(f"\033[31m✗ 后端不可达\033[0m  ({API_ROOT})")


def cmd_login(args: argparse.Namespace) -> None:
    """登录并保存 token（access token 仅经 HttpOnly Cookie 下发，从 Set-Cookie 解析）。"""
    data = {"username": args.username, "password": args.password}
    resp, headers = _api("POST", "/auth/login", data, raw_headers=True)
    token = resp.get("access_token") or resp.get("data", {}).get("access_token")
    if not token and headers:
        for value in headers.get_all("Set-Cookie") or []:
            for part in value.split(";"):
                if part.strip().startswith("access_token="):
                    token = part.split("=", 1)[1]
    if token:
        _save_config({"access_token": token, "username": args.username})
        print(f"\033[32m✓ 已登录为 {args.username}\033[0m")
    else:
        print("\033[31m登录失败：未返回 token\033[0m")
        sys.exit(1)


def cmd_api_list() -> None:
    """列出 API 端点（从 /openapi.json 读取）。"""
    try:
        resp = _api("GET", f"{API_ROOT}/openapi.json")
        paths = resp.get("paths", {})
        for p, methods in sorted(paths.items()):
            for method in methods:
                summary = methods[method].get("summary", "")
                color = _method_color(method)
                print(f"  {color}{method:7}\033[0m {p}  {summary}")
    except SystemExit:
        # 降级方案：列出已知端点
        print("  GET    /health")
        print("  GET    /api/v1/auth/me")
        print("  POST   /api/v1/chat")
        print("  POST   /api/v1/agent/run")
        print("  ...  (无法获取完整 OpenAPI 规范)")


def _method_color(method: str) -> str:
    """按 HTTP 方法返回终端 ANSI 颜色码；未知方法返回空串。"""
    colors = {"GET": "\033[32m", "POST": "\033[33m", "PUT": "\033[34m",
              "DELETE": "\033[31m", "PATCH": "\033[35m"}
    return colors.get(method.upper(), "")


def cmd_agent_run(args: argparse.Namespace) -> None:
    """运行 Agent 任务。"""
    data = {"input": " ".join(args.prompt)}
    if args.model:
        data["model"] = args.model
    resp = _api("POST", "/agent/run", data)
    output = resp.get("output") or resp.get("data", {}).get("output", "")
    iterations = resp.get("iterations") or resp.get("data", {}).get("iterations", 0)
    print(output)
    print(f"\n\033[90m— {iterations} 次迭代完成\033[0m")


def cmd_agent_tools() -> None:
    """列出 Agent 可用工具。"""
    resp = _api("GET", "/agent/tools")
    tools = resp.get("tools", [])
    for t in tools:
        avail = "\033[32m✓\033[0m" if t.get("available", True) else "\033[31m✗\033[0m"
        print(f"  {avail} {t['name']}: {t.get('description', '')}")


def cmd_chat(args: argparse.Namespace) -> None:
    """发送对话（仅生成，不流式）。"""
    data = {"messages": [{"role": "user", "content": " ".join(args.prompt)}]}
    resp = _api("POST", "/chat/generate", data)
    content = resp.get("content") or resp.get("data", {}).get("content", "")
    print(content)


def cmd_models() -> None:
    """列出可用模型。"""
    resp = _api("GET", "/models")
    models = resp if isinstance(resp, list) else resp.get(
            "models", resp.get("data", [])
        )
    for m in models:
        name = m if isinstance(m, str) else m.get("name", str(m))
        print(f"  📦 {name}")


def cmd_whoami() -> None:
    """显示当前登录用户。"""
    cfg = _load_config()
    if cfg.get("username"):
        print(f"  {cfg['username']} (token: ...{cfg['access_token'][-8:]})")
    else:
        print("  \033[90m未登录 — 使用 hipos login 登录\033[0m")


def cmd_dashboard() -> None:
    """查看用量统计。"""
    resp = _api("GET", "/dashboard/analysis")
    overview = resp.get("overview") or resp.get("data", {}).get("overview", {})
    print("  \033[1m仪表盘总览\033[0m")
    print(f"  Token 消耗: {overview.get('total_tokens', 0):,}")
    print(f"  API 调用:   {overview.get('total_calls', 0)}")
    print(f"  对话数:     {overview.get('total_conversations', 0)}")
    print(f"  技能执行:   {overview.get('total_skill_executions', 0)}")


def cmd_doctor(args: argparse.Namespace) -> None:
    """本地环境自检（doctor.py）：依赖/配置/API key/迁移，退出码体现结论。"""
    from src.cli import doctor

    sys.exit(doctor.run(args.format))


# ── 技能管理 CLI ────────────────────────────────────────

def cmd_skill_list() -> None:
    """列出技能市场中的技能。"""
    resp = _api("GET", "/skills")
    items = (
        resp if isinstance(resp, list) else resp.get(
            "skills", resp.get("data", [])
        )
    )
    if not items:
        print("  \033[90m(技能市场为空)\033[0m")
        return
    for s in items:
        name = s.get("name", "?")
        ver = s.get("version", "")
        desc = (s.get("description") or "")[:64]
        author = s.get("author", "")
        print(f"  📦 {name} {ver}  ({author})")
        if desc:
            print(f"     {desc}")


def cmd_skill_install(args: argparse.Namespace) -> None:
    """切换技能安装状态 —— 真实调用 /skills/{id}/install。"""
    resp = _api("POST", f"/skills/{args.skill_id}/install")
    mark = "\033[32m✓ 已安装\033[0m" if resp.get("installed") else "\033[90m已卸载\033[0m"
    print(f"  📦 {args.skill_id} → {mark}")


def cmd_skill_test(args: argparse.Namespace) -> None:
    """测试技能 —— 向后端发送测试请求。"""
    resp = _api("POST", "/agent/run", {
        "input": args.input or "hello",
        "system_prompt": f"Use skill: {args.skill_id}",
    })
    output = resp.get("output") or resp.get("data", {}).get("output", "")
    print(output)


def main() -> None:
    """CLI 入口：构建 argparse 解析器并分发子命令（未匹配时打印帮助）。"""
    parser = argparse.ArgumentParser(
        prog="hipos",
        description="hipos AI 脚手架 —— 开发者 CLI",
    )
    parser.add_argument(
        "--api-base",
        default=API_BASE,
        help=f"后端 API 地址 (默认: {API_BASE})",
    )
    sub = parser.add_subparsers(dest="command", help="子命令")

    sub.add_parser("status", help="检查后端健康状态")

    login_p = sub.add_parser("login", help="登录并保存 token")
    login_p.add_argument("username")
    login_p.add_argument("password")

    sub.add_parser("whoami", help="显示当前登录用户")

    sub.add_parser("api-list", help="列出所有 API 端点")

    run_p = sub.add_parser("run", help="运行 Agent 任务")
    run_p.add_argument("prompt", nargs="+", help="任务描述")
    run_p.add_argument("--model", "-m", help="指定模型")

    sub.add_parser("tools", help="列出 Agent 可用工具")

    chat_p = sub.add_parser("chat", help="发送对话")
    chat_p.add_argument("prompt", nargs="+", help="对话内容")

    sub.add_parser("models", help="列出可用模型")

    sub.add_parser("dashboard", help="查看用量统计")

    doc_p = sub.add_parser("doctor", help="本地环境自检：依赖/配置/API key/迁移")
    doc_p.add_argument(
        "--format", choices=["text", "json", "md"], default="text",
        help="输出格式 (默认 text，CI 用 json)",
    )

    av_p = sub.add_parser("auth-validate", help="验证 RBAC 权限配置")
    av_p.add_argument("config", help="权限配置文件 (YAML/JSON)")

    skill_p = sub.add_parser("skill", help="技能管理")
    skill_sub = skill_p.add_subparsers(dest="skill_cmd")
    skill_sub.add_parser("list", help="列出技能")
    sk_i = skill_sub.add_parser("install", help="安装技能")
    sk_i.add_argument("skill_id")
    sk_t = skill_sub.add_parser("test", help="测试技能")
    sk_t.add_argument("skill_id")
    sk_t.add_argument("--input", "-i", default="hello", help="测试输入")

    args = parser.parse_args()

    if args.api_base:
        globals()["API_BASE"] = args.api_base
        globals()["API_ROOT"] = args.api_base.rsplit("/api/v1", 1)[0]

    commands: dict[str, Callable[[argparse.Namespace], Any]] = {
        "status": lambda _: cmd_status(),
        "login": lambda a: cmd_login(a),
        "whoami": lambda _: cmd_whoami(),
        "api-list": lambda _: cmd_api_list(),
        "run": lambda a: cmd_agent_run(a),
        "tools": lambda _: cmd_agent_tools(),
        "chat": lambda a: cmd_chat(a),
        "models": lambda _: cmd_models(),
        "dashboard": lambda _: cmd_dashboard(),
        "doctor": lambda a: cmd_doctor(a),
        "auth-validate": lambda a: cmd_auth_validate(a),
        "skill": lambda a: _dispatch_skill(a),
    }

    if args.command in commands:
        commands[args.command](args)
    else:
        parser.print_help()


def _dispatch_skill(args: argparse.Namespace) -> None:
    """技能子命令分发。"""
    sc = getattr(args, "skill_cmd", None)
    if sc == "list":
        cmd_skill_list()
    elif sc == "install":
        cmd_skill_install(args)
    elif sc == "test":
        cmd_skill_test(args)
    else:
        print("  用法: hipos skill {list|install <id>|test <id>}")


if __name__ == "__main__":
    main()

# ── 权限校验 ─────────────────────────────────────────

def cmd_auth_validate(args: argparse.Namespace) -> None:
    """验证 RBAC 权限配置。"""
    import json
    from pathlib import Path

    fpath = Path(args.config)
    if not fpath.exists():
        print(f"\033[31m文件不存在: {args.config}\033[0m")
        sys.exit(1)

    try:
        if fpath.suffix in (".yaml", ".yml"):
            import yaml
            with open(fpath, encoding="utf-8") as fh:
                cfg = yaml.safe_load(fh)
        else:
            cfg = json.loads(fpath.read_text())
    except Exception as exc:
        print(f"\033[31m文件解析失败: {exc}\033[0m")
        sys.exit(1)

    issues = []
    roles = cfg.get("roles", {})
    if not roles:
        issues.append("缺少 'roles' 定义")
    for name, perms in roles.items():
        if not isinstance(name, str):
            issues.append(f"角色名必须是字符串: {name}")
        if not isinstance(perms, list):
            issues.append(f"角色 '{name}' 的权限必须是列表")
            continue
        for p in perms:
            if ":" not in str(p):
                issues.append(f"权限格式错误 (应为 resource:action): {p}")

    permissions = cfg.get("permissions", [])
    for p in permissions:
        if isinstance(p, str) and ":" not in p:
            issues.append(f"权限格式错误: {p}")

    if issues:
        print(f"\033[31m发现 {len(issues)} 个问题:\033[0m")
        for i in issues:
            print(f"  ✗ {i}")
        sys.exit(1)

    print("\033[32m✓ 权限配置有效\033[0m")
    print(f"  角色: {len(roles)} 个, 权限: {len(permissions)} 个")

