FROM astral/uv:0.14-python3.13-trixie-slim

# uid 1000 is the usual first user on Linux, so files the tools write in the mounted repo belong to you.
RUN useradd --uid 1000 --create-home app \
    && mkdir /app /opt/venv /models \
    && chown app:app /app /opt/venv /models
USER app
WORKDIR /app

# The virtual environment lives outside /app, because Compose mounts the repo over /app.
# The embedding model is downloaded to /models, a Compose volume.
# Tool caches live in /tmp, to keep them out of the repo.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/models \
    RUFF_CACHE_DIR=/tmp/ruff \
    PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest"

# Dependencies first: this slow layer is rebuilt only when they change.
COPY --chown=app:app pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache
# Pyright fetches its own files on first use; do that now rather than in every new container.
RUN pyright --version

COPY --chown=app:app . .
RUN uv sync --locked --no-cache
