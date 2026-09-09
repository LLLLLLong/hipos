"""业务编号生成工具 —— PREFIX-YYYYMMDD-XXXX。"""

from datetime import datetime
from uuid import uuid4


def generate_biz_code(prefix: str) -> str:
    """生成业务编号：PREFIX-YYYYMMDD-XXXX（4 位大写 hex）。"""
    return f"{prefix}-{datetime.now().strftime('%Y%m%d')}-{uuid4().hex[:4].upper()}"
