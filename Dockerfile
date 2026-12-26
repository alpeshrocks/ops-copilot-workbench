FROM node:22-slim AS web-build
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPSWORKBENCH_HOST=0.0.0.0 \
    OPSWORKBENCH_PORT=8812 \
    OPSWORKBENCH_DB_PATH=/app/data/workbench.db

RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY results/ ./results/
COPY --from=web-build /app/web/dist ./web/dist
RUN uv sync --frozen --no-dev && mkdir -p /app/data

EXPOSE 8812
CMD ["uv", "run", "--no-sync", "opsworkbench", "serve", "--host", "0.0.0.0", "--port", "8812"]
