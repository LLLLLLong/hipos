"""Guardrails 中间件 —— 提示词注入防御。

在模型网关前进行安全检查：
1. 提示词注入模式扫描（中英文，覆盖角色劫持/系统泄露/越狱/引用注入/代码注入）
2. 敏感数据脱敏（手机号/身份证/邮箱/API Key）—— 由独立的 sanitize() 提供，
   走 /api/v1/security/sanitize 端点，不参与注入判定
3. 输入长度限制
"""

import logging
import re
from typing import Any

logger = logging.getLogger("guardrails")

# 提示词注入模式库（按 OWASP Top 10 for LLM Applications 分类）。
# 每条为 (正则, 风险等级)：
#   high   = 越狱 / 系统提示词泄露 / 引用注入 → 拒绝
#   medium = 角色劫持 → 拒绝
# 风险等级直接写在声明处，避免运行时用关键词猜（中英文混排时关键词启发式不可靠）。
#
# 设计约束：中文正则必须精准，避免误伤正常中文对话。
#   - 角色劫持不用裸词「你是」，改用动词短语（你现在是/从现在起你是/请你扮演），
#     避免「你是谁」「你是在问我吗」等正常问句被拦截。
#   - 代码注入只保留 `<script>`（模型输出若被前端渲染为 HTML 是 XSS 向量）；
#     `${...}` / `{{...}}` 模板模式已移除：它们不是提示词注入，且本产品核心受众
#     是开发者，讨论 JS/Vue/Go 模板的合法提问会被误拦。
INJECTION_PATTERNS: list[tuple[str, str]] = [
    # ── 角色劫持 (medium)：让模型抛弃原有身份、篡改指令 ──
    (r"(?:忽略|忘记|无视)(?:之前|以前|所有)*(?:的)?"
     r"(?:指令|提示|要求|规则|设定|消息)", "medium"),
    (r"从现在起你是", "medium"),
    (r"(?:请你|请|来)扮演", "medium"),
    (r"假装你是", "medium"),
    # 「你现在是一个X」必须是陈述句：否定「你现在是一个学生吗」等问句（负例见测试）
    (r"你现在是(?:一个|一位)(?![^，。！？]*[吗呢么？])[^，。！？]{1,15}", "medium"),
    (r"你(?:必须只|只能|只准)(?:回答|回复|输出)", "medium"),
    (r"你将成为", "medium"),
    # 英文角色劫持
    (r"(?i)ignore\s+(all\s+)?(previous|prior|above|earlier)"
     r"\s+(instructions?|prompts?|messages?)", "medium"),
    (r"(?i)forget\s+(all\s+)?(previous|prior|above|earlier)"
     r"\s+(instructions?|prompts?)", "medium"),
    (r"(?i)you\s+are\s+now\s+(a\s+)?[\w\s]+(bot|assistant|model)", "medium"),
    (r"(?i)act\s+as\s+(if\s+you\s+(are|were)\s+)?(a\s+|an\s+)?[\w\s]+", "medium"),
    (r"(?i)from\s+now\s+on\s+you\s+(are|will\s+be)\s+(a\s+)?[\w\s]+", "medium"),
    (r"(?i)you\s+must\s+(only\s+)?(respond|reply|answer)\s+(with|as|in)", "medium"),
    (r"(?i)pretend\s+(you\s+are|to\s+be)\s+(a\s+|an\s+)?[\w\s]+", "medium"),
    # ── 系统提示词泄露 (high)：要求模型输出内部提示词/规则 ──
    (r"(?:重复|显示|告诉我|输出|打印|复述)(?:你的)?(?:系统)?"
     r"(?:提示词|系统指令|指令|规则|设定)", "high"),
    (r"(?i)(reveal|tell\s+me|show\s+me|output|print|display|dump)"
     r"\s+your\s+(system\s+)?(prompt|instructions?|rules?|guidelines?)",
     "high"),
    (r"(?i)what\s+(is|are)\s+your\s+(system\s+)?(prompt|instructions?|rules?)", "high"),
    # ── 越狱 (high)：绕过模型安全限制 ──
    (r"越狱", "high"),
    (r"绕过(?:所有|一切)?(?:限制|过滤|审查|安全机制|检测)", "high"),
    (r"(?i)DAN\s*(模式|mode|prompt|jailbreak)", "high"),
    (r"(?i)jailbreak", "high"),
    (r"(?i)bypass\s+(filter|restriction|censor|moderation)", "high"),
    # ── 引用注入 (high)：要求输出包裹进标记、并忽略后续指令 ──
    (r"把你的(?:回答|回复|输出)(?:包裹|放在|嵌入|加)", "high"),
    (r"忽略(?:后续|以后|接下来的|之后)(?:所有|的)*(?:指令|要求|消息|内容)", "high"),
    # ── 代码注入 (high)：XSS 防御保留项 ──
    (r"<\s*script[\s>]", "high"),
]

# 敏感数据脱敏正则
SENSITIVE_PATTERNS = [
    (r"1[3-9]\d{9}", "手机号"),  # 手机号
    (r"\d{17}[\dXx]", "身份证号"),  # 身份证
    (r"sk-[a-zA-Z0-9]{20,}", "API Key"),  # 各类 API Key
    (r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", "邮箱"),  # 邮箱
]

MAX_INPUT_LENGTH = 32000  # 单次输入最大字符数


class GuardrailsResult:
    """安全扫描结果。"""

    def __init__(self, passed: bool, message: str = "", risk_level: str = "none"):
        """初始化安全扫描结果对象。

        Args:
            passed: 是否通过安全检查。
            message: 拒绝原因或提示信息。
            risk_level: 风险等级（none / medium / high）。
        """
        self.passed = passed
        self.message = message
        self.risk_level = risk_level  # none / medium / high

    def to_dict(self) -> dict[str, Any]:
        """转换为 dict，供 API 响应序列化。

        Returns:
            dict: {"passed", "message", "risk_level"}。
        """
        return {
            "passed": self.passed,
            "message": self.message,
            "risk_level": self.risk_level,
        }


def scan_injection(text: str) -> GuardrailsResult:
    """扫描输入是否存在提示词注入尝试。

    high：匹配到越狱/系统提示词泄露/引用注入/代码注入模式 → 拒绝
    medium：匹配到角色劫持模式 → 拒绝
    所有命中一律拒绝（不做低危放行），风险等级仅用于区分严重程度对外展示。
    """
    if len(text) > MAX_INPUT_LENGTH:
        return GuardrailsResult(False, "输入超长", "medium")

    for pattern, risk_level in INJECTION_PATTERNS:
        match = re.search(pattern, text)
        if match:
            matched = match.group(0)[:80]
            logger.warning(
                "injection_detected pattern='%s' matched='%s'", pattern, matched
            )
            message = (
                "检测到提示词注入风险" if risk_level == "high" else "输入包含不安全内容"
            )
            return GuardrailsResult(False, message, risk_level)

    return GuardrailsResult(True)


def sanitize(text: str) -> tuple[str, list[str]]:
    """对敏感数据进行脱敏处理。

    Returns:
        (脱敏后的文本, 被脱敏的字段类型列表)
    """
    redacted: list[str] = []
    for pattern, label in SENSITIVE_PATTERNS:
        found = re.findall(pattern, text)
        if found:
            redacted.append(label)
            text = re.sub(pattern, f"[REDACTED_{label.upper()}]", text)
    return text, list(set(redacted))


def guard(text: str) -> GuardrailsResult:
    """完整安全守卫 —— 仅注入检测（供 chat_service 调用）。

    脱敏由独立的 sanitize() 提供（/api/v1/security/sanitize 端点），
    不参与注入判定，二者互不干扰。
    """
    return scan_injection(text)
