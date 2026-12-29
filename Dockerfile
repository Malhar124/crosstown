# One container for a public site: the web app on $PORT, and the gateway on 127.0.0.1:8000. The chats are in /data.
FROM node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6 AS web
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1 STANDALONE=true
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts
COPY web ./
RUN npm run build

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS gateway
COPY --from=ghcr.io/astral-sh/uv:0.9.16@sha256:ae9ff79d095a61faf534a882ad6378e8159d2ce322691153d68d2afac7422840 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
RUN useradd --system --user-group app && mkdir /data
WORKDIR /app
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=gateway /app/.venv .venv
COPY --from=web /web/.next/standalone web
COPY --from=web /web/.next/static web/.next/static
COPY gateway/crosstown gateway/crosstown
COPY evals/results.json evals/results.json
COPY ops/start.sh ops/start.sh
# The price list of LiteLLM comes from the package, not from the internet.
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=gateway PYTHONUNBUFFERED=1 \
    LITELLM_LOCAL_MODEL_COST_MAP=True NEXT_TELEMETRY_DISABLED=1 \
    CROSSTOWN_PUBLIC=true CROSSTOWN_LOCAL_MODEL=none CROSSTOWN_DB=/data/crosstown.db PORT=3000
CMD ["ops/start.sh"]
