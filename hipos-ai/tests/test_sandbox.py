"""沙箱单元测试 —— 正常执行 / 危险代码拦截 / 超时 / 截断 / 路径逃逸 / 异常不透出。"""

from pathlib import Path

import pytest

from src.agent.sandbox import file_read, file_write, run_python

MAX_OUTPUT = 64 * 1024


def _ws(tmp_path: Path) -> Path:
    (tmp_path / "data.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
    return tmp_path


# ── 正常执行 ────────────────────────────────────────────


def test_run_python_success(tmp_path):
    result = run_python("print(1 + 1)", _ws(tmp_path))
    assert result.exit_code == 0
    assert "2" in result.stdout
    assert result.stderr == ""
    assert result.artifacts == []


# ── 危险代码拦截 ────────────────────────────────────────


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "import os.path",
        "import subprocess",
        "import sys",
        "import socket",
        "from urllib.request import urlopen",
        "import requests",
        "import ftplib",
    ],
)
def test_run_python_rejects_dangerous_import(code, tmp_path):
    result = run_python(code, _ws(tmp_path))
    assert result.exit_code == -1
    assert "被禁用" in result.stderr


@pytest.mark.parametrize("code", ["__import__('os')", "open('secret.txt')"])
def test_run_python_rejects_forbidden_names(code, tmp_path):
    result = run_python(code, _ws(tmp_path))
    assert result.exit_code == -1
    assert "被禁用" in result.stderr


def test_rejected_code_has_no_traceback(tmp_path):
    ws = _ws(tmp_path)
    result = run_python("import os", ws)
    assert "Traceback" not in result.stderr
    assert str(ws) not in result.stderr


# ── 超时 / 截断 / 产物 ──────────────────────────────────


def test_run_python_timeout_kills_child(tmp_path):
    result = run_python("while True: pass", _ws(tmp_path), timeout=2)
    assert result.exit_code == -1
    assert "超时" in result.stderr


def test_run_python_truncates_output(tmp_path):
    result = run_python("print('x' * 200000)", _ws(tmp_path))
    assert result.exit_code == 0
    assert len(result.stdout) == MAX_OUTPUT


def test_run_python_scans_artifacts(tmp_path):
    ws = _ws(tmp_path)
    code = (
        "from pathlib import Path\n"
        "Path('chart.png').write_bytes(b'\\x89PNG')\n"
        "print('ok')"
    )
    result = run_python(code, ws)
    assert result.exit_code == 0
    assert result.artifacts == ["chart.png"]
    assert (ws / "chart.png").exists()


def test_run_python_error_does_not_leak_host_paths(tmp_path):
    ws = _ws(tmp_path)
    result = run_python("1/0", ws)
    assert result.exit_code != 0
    # 用户代码的 traceback 可作为工具结果返回给 LLM，但不得泄露工作区主机路径
    assert str(ws) not in result.stderr


# ── 工作区受限读写 ──────────────────────────────────────


def test_file_read_normal(tmp_path):
    ws = _ws(tmp_path)
    assert "a,b" in file_read("data.csv", ws)


@pytest.mark.parametrize(
    "path", ["../../secret.txt", "..\\..\\secret.txt", "C:/Windows/system32/drivers/etc/hosts"]
)
def test_file_read_rejects_traversal(path, tmp_path):
    ws = _ws(tmp_path)
    out = file_read(path, ws)
    assert "错误" in out
    assert str(ws) not in out


def test_file_write_roundtrip(tmp_path):
    ws = _ws(tmp_path)
    out = file_write("out/result.txt", "hello", ws)
    assert "已写入" in out
    assert (ws / "out" / "result.txt").read_text(encoding="utf-8") == "hello"


@pytest.mark.parametrize("path", ["../../evil.txt", "C:\\Windows\\evil.txt"])
def test_file_write_rejects_traversal(path, tmp_path):
    ws = _ws(tmp_path)
    out = file_write(path, "x", ws)
    assert "错误" in out
    assert not (tmp_path.parent / "evil.txt").exists()
