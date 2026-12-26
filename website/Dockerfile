# The website, without the AI model. Built from the project folder, because it also needs checker/. See compose.yaml.
# Recordings and the database are never copied in: data/ is attached when the container runs.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS base
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/website/.venv/bin:$PATH"
WORKDIR /app/website
COPY website/pyproject.toml website/uv.lock website/.python-version ./
RUN uv sync --locked --no-install-project --no-dev
COPY --chown=1000:1000 checker /app/checker
COPY --chown=1000:1000 website/examcandor examcandor

# The tests make their own temporary database, so they need PostgreSQL's programs and a named user.
FROM base AS test
RUN apt-get update && apt-get install -y --no-install-recommends postgresql && rm -rf /var/lib/apt/lists/*
RUN uv sync --locked --no-install-project && useradd -u 1000 -m tester && chown tester /app/website
COPY --chown=1000:1000 website/tests tests
COPY --chown=1000:1000 website/autostart.sh website/models.sh ./
USER tester
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS web
USER 1000:1000
CMD ["python", "-m", "examcandor", "serve"]
