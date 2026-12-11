FROM node:24-bookworm-slim AS frontend
ARG EMAIL_AGENT_WEB_BASE=/
ENV EMAIL_AGENT_WEB_BASE=${EMAIL_AGENT_WEB_BASE}
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 \
    PYTHONPATH=/app/src EMAIL_AGENT_PROJECT_ROOT=/app \
    EMAIL_AGENT_DEPLOYMENT=server EMAIL_AGENT_DRY_RUN=true
WORKDIR /app
COPY requirements-runtime.txt requirements-server.lock ./
RUN pip install --no-cache-dir -r requirements-runtime.txt -c requirements-server.lock \
    && pip check \
    && groupadd --gid 1000 agent && useradd --uid 1000 --gid agent --no-create-home agent
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY --from=frontend /build/dist/ ./frontend/dist/
RUN mkdir -p data tokens .runtime && chown agent:agent data tokens .runtime
USER 1000:1000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3).read()"
CMD ["python", "-m", "email_agent.workers.server"]
