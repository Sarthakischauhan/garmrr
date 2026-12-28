# What a local sandbox starts from: common tools, and the packages garmrr's own tests need. It runs without a network.
FROM node:22-bookworm-slim AS node
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep make gcc libc6-dev && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && pip install --no-cache-dir uv==0.13.15 pytest ruff==0.14.9
COPY pyproject.toml uv.lock README.md /deps/
RUN cd /deps && uv export --locked --all-extras --no-emit-project -q -o r.txt && uv pip install --system --no-cache -r r.txt
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
