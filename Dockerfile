FROM ghcr.io/astral-sh/uv:0.13.15 AS uv
FROM python:3.13-slim
LABEL org.opencontainers.image.source="https://github.com/ryanyychen-home/card-wallet"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH" CARD_WALLET_DATA_DIR=/data
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY accounts/ accounts/
COPY config/ config/
COPY wallet/ wallet/
COPY templates/ templates/
COPY static/ static/
COPY manage.py ./
RUN DJANGO_SECRET_KEY=build-only-not-a-runtime-secret DJANGO_DEBUG=false uv run --no-sync manage.py collectstatic --noinput \
    && groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app \
    && mkdir /data && chown 10001:10001 /data && chown -R 10001:10001 /app/staticfiles
USER 10001:10001
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--timeout", "120", "--worker-tmp-dir", "/tmp", "--no-control-socket", "--access-logfile", "-", "--error-logfile", "-"]
