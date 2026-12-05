# Debian 12 (bookworm) dipin agar driver Node milik Playwright mendapat libatomic1.
# Base `python:3.12-slim` sekarang Debian 13 (trixie) dan gagal: libatomic.so.1 missing.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# libatomic1 wajib untuk driver Node Playwright di Debian; sisanya diurus --with-deps.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev \
    && uv run playwright install --with-deps chromium

# CLI OSINT tools (curl, dig, whois) untuk transkrip bukti reproduktif di dossier PDF.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl dnsutils whois \
    && rm -rf /var/lib/apt/lists/*

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data/screenshots /app/data/evidence \
    && chown -R appuser:appuser /app /ms-playwright

USER appuser

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
