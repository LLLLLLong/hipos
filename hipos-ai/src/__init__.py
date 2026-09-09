"""hipos AI 后端引擎。

启动时自动将 stdout/stderr 强制设为 UTF-8，解决 Windows 终端 GBK 编码问题。
"""

import io
import sys
from typing import cast

if sys.stdout.encoding != "utf-8":
    cast(io.TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding != "utf-8":
    cast(io.TextIOWrapper, sys.stderr).reconfigure(encoding="utf-8", errors="replace")
