FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /srv/backend
ENV UV_LINK_MODE=copy PATH="/srv/backend/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    PACK_PATH=/srv/pack UPLOAD_DIR=/tmp/arbio-uploads
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-dev
COPY alembic.ini ./
COPY alembic ./alembic
COPY config ./config
COPY data/pack /srv/pack
COPY app ./app
USER 65534:65534
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 4000"]
