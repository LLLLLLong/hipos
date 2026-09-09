"""摘要图表渲染测试 —— report_data.json → 系统模板渲染 PNG。

覆盖：合法 digest（bar+line）落盘 PNG；缺失/畸形 JSON 静默空；不支持 type 与
超量系列只渲染支持的前 3；超长序列降采样不崩；单图失败隔离不影响其它图。
"""

import json

from src.agent.chart_renderer import REPORT_DIGEST, render_digest_charts


def _write_digest(tmp_path, payload) -> None:
    (tmp_path / REPORT_DIGEST).write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


async def test_render_bar_and_line_charts(tmp_path):
    """合法 digest（bar + line）→ 各生成一张 PNG 且落盘为真实图片。"""
    _write_digest(tmp_path, {
        "series": {
            "月度销量": {
                "type": "bar",
                "x": ["1月", "2月", "3月"],
                "y": [10, 20, 15],
                "title": "月度销量对比",
            },
            "走势": {"type": "line", "x": [1, 2, 3], "y": [1.5, 2.5, 2.0], "title": "销量走势"},
        }
    })
    files = await render_digest_charts(tmp_path)
    assert files == ["chart_0_月度销量.png", "chart_1_走势.png"]
    for name in files:
        assert (tmp_path / name).read_bytes().startswith(b"\x89PNG")


async def test_missing_or_malformed_digest_returns_empty(tmp_path):
    """文件缺失 / JSON 畸形 / series 非 dict → 空列表，不抛异常。"""
    assert await render_digest_charts(tmp_path) == []  # 文件缺失
    (tmp_path / REPORT_DIGEST).write_text("{ 这不是合法 JSON", encoding="utf-8")
    assert await render_digest_charts(tmp_path) == []  # 畸形 JSON
    _write_digest(tmp_path, {"series": []})
    assert await render_digest_charts(tmp_path) == []  # series 类型非法


async def test_unsupported_type_and_cap_only_render_first_three(tmp_path):
    """含不支持 type 且系列 >3 → 只渲染「支持的前 3」，超量与不支持一律不落盘。"""
    digest = {"series": {}}
    digest["series"]["散点"] = {"type": "scatter", "x": [1], "y": [1], "title": "不支持"}
    for i in range(1, 6):  # 5 个支持系列，cap 3
        digest["series"][f"s{i}"] = {
            "type": "bar", "x": ["a", "b"], "y": [i, i + 1], "title": f"图{i}",
        }
    _write_digest(tmp_path, digest)
    files = await render_digest_charts(tmp_path)
    assert files == ["chart_0_s1.png", "chart_1_s2.png", "chart_2_s3.png"]
    assert sorted(p.name for p in tmp_path.glob("chart_*.png")) == files


async def test_long_series_downsampled_without_crash(tmp_path):
    """单系列 y 超长（2000 点）且 x 缺失 → 走降采样 + 序号轴回退，正常出一张图。"""
    _write_digest(tmp_path, {
        "series": {"long": {"type": "line", "y": list(range(2000)), "title": "超长序列"}}
    })
    files = await render_digest_charts(tmp_path)
    assert files == ["chart_0_long.png"]
    assert (tmp_path / "chart_0_long.png").read_bytes().startswith(b"\x89PNG")


async def test_single_chart_failure_skipped_others_render(tmp_path, monkeypatch):
    """单图渲染异常被隔离跳过，不影响前后其它系列出图（序号按成功图连续）。"""
    from src.agent import chart_renderer as cr

    original_plot = cr._plot

    def _flaky(kind, ax, x, y):
        if y and y[0] == 999:  # 仅模拟「坏」系列的确定性失败
            raise RuntimeError("模拟单图渲染失败")
        return original_plot(kind, ax, x, y)

    monkeypatch.setattr(cr, "_plot", _flaky)
    _write_digest(tmp_path, {
        "series": {
            "ok": {"type": "bar", "x": ["a"], "y": [1], "title": "正常"},
            "bad": {"type": "line", "x": ["a"], "y": [999], "title": "坏数据"},
            "ok2": {"type": "pie", "x": ["a", "b"], "y": [2, 3], "title": "正常2"},
        }
    })
    files = await render_digest_charts(tmp_path)
    assert files == ["chart_0_ok.png", "chart_1_ok2.png"]
    assert not (tmp_path / "chart_1_bad.png").exists()
