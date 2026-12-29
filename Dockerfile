FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy PYTHONDONTWRITEBYTECODE=1 BOT_DATA_DIR=/data
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-cache
COPY app ./app
RUN useradd --uid 1000 --no-create-home bot && install -d -o bot /data
USER bot
EXPOSE 8788 8789
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8788/api/state', timeout=4)"]
# Lắng nghe trong container; compose.yaml chỉ mở cổng 8788 cho chính máy này.
CMD ["/app/.venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8788", "--no-access-log"]
