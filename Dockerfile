FROM python:3.12-slim AS server
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH UV_PYTHON_DOWNLOADS=never HOST=0.0.0.0 PORT=8080
RUN apt-get update && apt-get install -y --no-install-recommends ripgrep util-linux && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.13.15
COPY pyproject.toml uv.lock README.md ./
COPY src/garmrr ./src/garmrr
RUN uv sync --locked --no-editable --no-dev --all-extras
COPY src/garmrr/server/start.sh /app/start.sh
ENV STATE_DB=/data/reviews.sqlite3 SNAPSHOT_ROOT=/data/snapshots SESSION_DIR=/data/sessions
EXPOSE 8080
CMD ["/app/start.sh"]

# With the Docker command, for a server that runs its sandboxes in the same Docker (local/compose.yaml).
FROM server AS docker
COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker

FROM server
