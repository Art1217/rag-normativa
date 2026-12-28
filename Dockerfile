# Un solo servicio para Cloud Run: FastAPI sirve la API (/api/*) y el frontend estático (/*).

# --- 1) Frontend: Next.js → HTML/JS/CSS estáticos en frontend/out ---------------------------
FROM node:24-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2) Backend: Python 3.12 + dependencias con uv -----------------------------------------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.13.10

WORKDIR /app/backend
# Dependencias primero (capa cacheable): solo cambian si cambia el lockfile.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Código y datos que la API necesita, con la misma estructura que el repo.
COPY backend/app ./app
COPY eval/reports /app/eval/reports
# Lista de fuentes: la usa el job semanal de reindexación, que corre con esta misma imagen.
COPY data/sources.yaml /app/data/sources.yaml
COPY --from=frontend /src/frontend/out /app/frontend/out

# Usuario sin privilegios.
RUN useradd --create-home --uid 10001 appuser
USER appuser

# Cloud Run inyecta $PORT (8080 por defecto).
ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.api.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
