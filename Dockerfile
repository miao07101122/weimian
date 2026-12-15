# 未眠记忆服务（真实后端 + 记忆管理页 /memory/）
# 用法见 docker-compose.yml 和 README「用 docker compose 跑真后端」。
FROM python:3.12-slim

# 国内网络装依赖慢可以换源：在 .env 里设 WEIMIAN_PIP_INDEX_URL（compose 会传进来），不设就用官方 PyPI。
ARG PIP_INDEX_URL=""
ARG PIP_DEFAULT_TIMEOUT=60

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEIMIAN_MEMORY_DATA=/data

WORKDIR /app
COPY pyproject.toml ./
COPY weimian_memory ./weimian_memory
RUN if [ -n "$PIP_INDEX_URL" ]; then export PIP_INDEX_URL; else unset PIP_INDEX_URL; fi \
 && pip install --no-cache-dir --retries 5 --timeout "$PIP_DEFAULT_TIMEOUT" . \
 && useradd --uid 10001 --no-create-home app \
 && mkdir -p /data && chown app /data

USER app
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "--factory", "weimian_memory.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
