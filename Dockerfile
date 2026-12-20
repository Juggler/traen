# syntax=docker/dockerfile:1
#
# The traen app image: the FastAPI host (`traen serve`) that serves the dashboard
# SPA, the REST `/api`, Google login and `/mcp`, all single-origin. It runs as the
# Scaleway Serverless Container in infra/scaleway/app.tf.
#
# Two stages: build the Svelte/Vite dashboard, then assemble the Python app.

# ── Stage 1: build the dashboard SPA → /web/dist ──────────────────────────────
FROM node:22-slim AS web
WORKDIR /web
# Install against the committed lockfile for a reproducible build.
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build            # Vite → /web/dist

# ── Stage 2: the Python app ───────────────────────────────────────────────────
FROM python:3.12-slim AS app
WORKDIR /app

# tzdata + TZ: the PROCESS zone (traen.timezone.local_zone) — the fallback
# calendar for an athlete with no stored zone, and "today" on the unscoped
# paths (the scheduled Jobs, dashboard as_of before a scope is entered).
# Without it a Copenhagen athlete gets yesterday's dashboard between local
# midnight and 02:00. The athlete's OWN calendar is `athletes.timezone`
# (`traen athlete set-timezone`, audit §2.14), resolved per scope by
# use_athlete(); tzdata is what makes both resolve on this image.
# ca-certificates: `httpx2` (the SDK for Claude, authlib's Google sign-in) trusts the system's
# CA store, not certifi (D285); the base image has it today, and this keeps it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ENV TZ=Europe/Copenhagen \
    PYTHONUNBUFFERED=1

# psycopg[binary], cryptography, and pydantic-core all ship
# cp312 manylinux wheels, so the slim image needs no compiler or system libpq.
# uv is pinned for the reason the next comment gives: a floating tag changes the build
# with no commit to blame. Raise it on purpose, in its own PR.
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /usr/local/bin/
# UV_COMPILE_BYTECODE: each `uv sync` writes the `.pyc` of every package it installs into
# site-packages, for the reason the editable tree is compiled below: the runtime user cannot
# write `__pycache__` there, so without it every process recompiles its imports on each cold start.
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# Dependency layer first (cache-friendly, and PINNED: uv sync --locked installs
# exactly uv.lock — a pip install against >= ranges would ship whatever resolved
# at build time, versions nothing ever tested). `--locked`, not `--frozen`:
# --frozen ships a STALE lock silently, and did — uv.lock predated the OpenAI
# port until 2026-08-30, so every image built in that window lacked the
# `openai` SDK the swim parse needs. --locked fails the build
# instead; the `lockfile-covers-deps` harness check fails the PR first.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# The app resolves several assets at runtime relative to the repo root, computed
# as Path(__file__).parents[2] from inside the installed package:
#   • traen/db/migrate.py → alembic.ini + alembic/      (schema + RLS migrations)
#   • traen/app/tools/skills.py → docs/mcp/ (the authoring contract, which
#                                 read_authoring_contract serves)
#   • traen/chat/prompt.py → plugins/traen/skills/ (the in-app coach's system prompt
#                            carries the athlete-notes skill and the evidence themes)
# uv sync installs the project EDITABLE, keeping the traen package in this tree so
# parents[2] resolves to /app (where those assets live) while still creating the
# `traen` console script. web/dist is resolved relative to the working directory.
COPY traen ./traen
COPY alembic ./alembic
COPY alembic.ini ./
COPY docs/mcp ./docs/mcp
COPY plugins/traen/skills ./plugins/traen/skills
# The slot runner the scheduled Jobs start (cron/run.sh: the mirror sync and doctor).
COPY cron ./cron
RUN uv sync --locked --no-dev
# The editable `traen` tree is compiled here because the runtime user below cannot write
# `__pycache__` beside it: without this every process (the app, and each Job step) would
# recompile the package on import, a slower cold start for nothing.
RUN .venv/bin/python -m compileall -q traen

# The built dashboard (served single-origin when web/dist is present).
COPY --from=web /web/dist ./web/dist

ENV PATH="/app/.venv/bin:${PATH}"

# The user the image runs as (`USER`, last): the app and both Jobs only read /app, left
# root-owned, and their one write, the Garmin token directories, goes to /tmp (`tempfile`).
# Port 8080 needs no capability. A system user with a home, so a library that looks for ~
# finds one.
RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin traen

# The commit this image was built from (the deploy job passes the pushed commit). A
# prediction record names the build that issued it (session stimulus W2c); the image has
# no .git to ask. Declared last so a new commit invalidates no earlier layer.
ARG BUILD_COMMIT=""
ENV BUILD_COMMIT=${BUILD_COMMIT}

# The port the container listens on (`port` in infra/scaleway/app.tf).
EXPOSE 8080
USER traen
CMD ["traen", "serve", "--host", "0.0.0.0", "--port", "8080"]
