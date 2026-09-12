# hipos AI Backend — Dockerfile
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
COPY alembic/ alembic/
COPY alembic.ini ./

# 中文字体：出图的中文标题/轴标签/图例依赖。slim 基础镜像零字体，
# 缺则 matplotlib 落到 DejaVu Sans（无 CJK 字形），图中中文渲染成方块。
# 选文泉驿而非 fonts-noto-cjk：后者 100MB+，前者约 15MB，出图够用。
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

# 装 demo extra（pandas/matplotlib/openpyxl/xlrd）：Agent 沙箱出图与 xlsx 解析依赖，
# 不装则模型降级为纯文本回答（图不落 PNG）、xlsx 索引卡在 processing
RUN pip install --no-cache-dir -e ".[demo]"

EXPOSE 8002
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8002"]
