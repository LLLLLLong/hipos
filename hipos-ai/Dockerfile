# hipos AI Backend — Dockerfile
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
COPY prompts/ prompts/
COPY skills/ skills/
COPY alembic/ alembic/
COPY alembic.ini ./

RUN pip install --no-cache-dir -e .

EXPOSE 8002
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8002"]
