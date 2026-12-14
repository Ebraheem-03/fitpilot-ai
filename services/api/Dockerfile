# FitPilot API production image (ADR-0005, M5 S0). Build from the REPO ROOT so data/ is in context:
#   docker build -f services/api/Dockerfile -t fitpilot-api .
# The layout mirrors the repo (/app/services/api, /app/data), and FITPILOT_DATA_DIR names the data
# root explicitly (app/core/paths.py). Only the data read at runtime is copied: the exercise
# catalogue (incl. _schema/cue-rules.json) and the nutrition tables; .dockerignore keeps the rest out.
FROM python:3.13-slim

# Pinned, not :latest, so a uv release can't change the build under us.
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app/services/api

# Dependencies first (cached layer). --frozen: the lockfile must match pyproject, or the build fails.
COPY services/api/pyproject.toml services/api/uv.lock ./
RUN uv sync --frozen --no-dev

COPY services/api/alembic.ini ./
COPY services/api/alembic ./alembic
COPY services/api/app ./app
COPY data/exercise-catalog /app/data/exercise-catalog
COPY data/nutrition /app/data/nutrition

RUN useradd --system --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin fitpilot
USER 10001

ENV PATH="/app/services/api/.venv/bin:${PATH}" \
    FITPILOT_DATA_DIR=/app/data \
    PORT=8000
EXPOSE 8000

# Render sets $PORT; default 8000. `exec` makes uvicorn PID 1 so it gets SIGTERM directly.
# Migrations are a separate step: `docker run --rm <image> alembic upgrade head`.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\""]
