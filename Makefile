# How garmrr runs on this machine. local/README.md has the first steps.
LOCAL = docker compose -f compose.yaml -f local/compose.yaml
FULL = docker compose -f compose.yaml
MODE ?= local
RUN = $(if $(filter full,$(MODE)),$(FULL),$(LOCAL))
GIT = $(shell cd "$$(git rev-parse --git-common-dir)" && pwd)
.PHONY: help local full try test signin tunnel status stop check python node lint

help:  ## This list
	@awk -F ':.*## ' '/^[a-z]+:.*## / {printf "make %-8s %s\n", $$1, $$2}' Makefile

local:  ## Server, with sandboxes in this machine's Docker
	$(LOCAL) up -d --build

full:  ## Server, with sandboxes on Fly, as in production
	$(FULL) up -d --build

try:  ## One review, printed and not posted: make try PR=<link> [MODE=full]. Costs a model run
	$(if $(PR),,$(error Name a pull request: make try PR=<link>))
	$(RUN) build -q
	$(RUN) run --rm --no-deps garmrr /app/start.sh review "$(PR)"

test:  ## Every test, in a container without a network. Costs nothing
	docker build -q -t garmrr-sandbox -f local/Dockerfile .
	docker run --rm --network=none -v "$(CURDIR):$(CURDIR):ro" -v "$(GIT):$(GIT):ro" -w "$(CURDIR)" -e PYTHONPATH=src \
		-e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" garmrr-sandbox make -skj3 -Otarget check

signin:  ## Sign garmrr in to Grok
	$(FULL) exec -T -u 10001 garmrr python -u - < local/signin.py

tunnel:  ## Connect GitHub to the tunnel, and list the events it missed. Send some again: make tunnel RESEND="ID ID"
	$(if $(RESEND),,$(FULL) up -d --no-deps --no-recreate tunnel)
	$(FULL) exec -T garmrr python - $(RESEND) < local/tunnel.py

status:  ## What is running, and in which mode
	@$(FULL) ps
	@$(FULL) exec -T garmrr sh -c 'echo "Sandboxes: $$EXECUTION_BACKEND. Posts to GitHub: $$PUBLISH"'

stop:  ## Stop everything. Reviews and the sign-in are kept
	$(LOCAL) down

check: python node lint

python:
	find tests -name "test_*.py" | sed "s|/|.|g; s|.py$$||" | xargs -P 4 -n 4 python -m unittest -q

node:
	node --test --test-reporter=dot "tests/*/*.test.mjs"

lint:
	ruff check --no-cache
