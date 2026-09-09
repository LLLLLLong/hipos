"""chat.stream SSE 流式解析测试 —— 只透出 content 事件，忽略工具轨迹与 [DONE]。"""

from hipos import HiposClient


def test_stream_parses_content_events_only(fake_httpx):
    client = HiposClient(api_key="k")
    chunks = list(client.chat.stream("讲个笑话"))

    assert chunks == ["你好", "，1+1=2"]
