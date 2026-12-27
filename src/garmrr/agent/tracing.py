"""Opt-in OTLP export to Langfuse.

Prompts, code, tool arguments, outputs, exception text and the names of people and repositories are exported
only with LANGFUSE_CAPTURE_CONTENT=true, and credentials are masked first.
"""

import hashlib
import json
import logging
import os
import traceback
import uuid
from base64 import b64encode
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from urllib.parse import urlsplit

from garmrr.agent.models.text import redact
from garmrr.agent.version import agent_version

CONTENT_CHARS = 200_000
SHARED_CHARS = CONTENT_CHARS // 4
identity = ContextVar("identity", default=None)


def connection():
    public = os.getenv("LANGFUSE_PUBLIC_KEY")
    private = os.getenv("LANGFUSE_SECRET_KEY")
    if not (public and private):
        return None
    url = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com").rstrip("/")
    if urlsplit(url).scheme != "https":
        raise ValueError("Use an HTTPS Langfuse endpoint")
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    project_id = os.getenv("LANGFUSE_PROJECT_ID")
    if project_id:
        headers = {"Authorization": "Bearer " + private, "langfuse-project-id": project_id}
    else:
        header = b64encode(f"{public}:{private}".encode()).decode()
        headers = {"Authorization": "Basic " + header}
    return OTLPSpanExporter(
        endpoint=url + "/api/public/otel/v1/traces", headers={**headers, "x-langfuse-ingestion-version": "4"}, timeout=5
    )


@lru_cache
def provider():
    exporter = connection()
    if exporter is None:
        return None
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    created = TracerProvider(resource=Resource({"service.name": "garmrr"}))
    created.add_span_processor(BatchSpanProcessor(exporter, max_export_batch_size=32))
    return created


def tracer():
    current = provider()
    return current and current.get_tracer("garmrr")


def shutdown():
    if provider.cache_info().currsize and (current := provider()):
        current.shutdown()
    provider.cache_clear()


def check():
    exporter = connection()
    if exporter is None:
        return False
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SpanExportResult

    span = TracerProvider().get_tracer("garmrr").start_span("garmrr.check", attributes=labels("garmrr.check", "span", {}))
    span.end()
    return exporter.export([span]) is SpanExportResult.SUCCESS


def captures():
    return os.getenv("LANGFUSE_CAPTURE_CONTENT") == "true"


def clean(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def encode(value):
    value = clean(value)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(text) > CONTENT_CHARS:
        text = text[:CONTENT_CHARS] + f"\n[truncated from {len(text)} characters]"
    return text


def private(value):
    return value if captures() else "anon-" + hashlib.sha256(value.encode()).hexdigest()[:16]


def identify(name, session=None, user=None, tags=()):
    if session is None:
        session, user, tags = "debug-" + uuid.uuid4().hex[:12], "local", ["debug"]
    else:
        session, user = private(session), private(user or "unknown")
    return {"langfuse.trace.name": name, "langfuse.session.id": session, "langfuse.user.id": user,
            "langfuse.trace.tags": list(tags)}


def pull_request(pull, pr, publish):
    tags = ["published" if publish else "dry_run", *(["repo:" + pull.repo] if captures() else [])]
    return dict(session=f"{pull.repo}#{pull.number}", user=(pr.get("user") or {}).get("login"), tags=tags)


def annotate(observation, *, input=None, output=None, level=None, message=None, model=None, parameters=None, usage=None,
             first_token=None, metadata=None):
    if observation is None:
        return
    if level == "ERROR":
        from opentelemetry.trace import StatusCode

        observation.set_status(StatusCode.ERROR, message)
    fields = {"level": level, "status_message": message, "model.name": model,
              "model.parameters": json.dumps(parameters) if parameters else None,
              "usage_details": json.dumps(usage) if usage else None,
              "completion_start_time": first_token.isoformat() if first_token else None}
    if captures():
        fields.update({name: encode(value) for name, value in (("input", input), ("output", output)) if value is not None})
    for name, value in fields.items():
        if value is not None:
            observation.set_attribute("langfuse.observation." + name, value)
    for name, value in (metadata or {}).items():
        observation.set_attribute(name, value)


def failed(observation, exc):
    annotate(observation, level="ERROR", message=type(exc).__name__)
    text = {"exception.message": str(exc), "exception.stacktrace": "".join(traceback.format_exception(exc))}
    observation.record_exception(exc, {k: redact(v) if captures() else "" for k, v in text.items()})


def labels(name, kind, attributes):
    return {"langfuse.observation.type": kind, "langfuse.version": agent_version(),
            **(identity.get() or identify(name)), **attributes}


def start(name, kind, **attributes):
    try:
        client = tracer()
    except Exception:
        return None
    return client and client.start_span(name, attributes=labels(name, kind, attributes))


@contextmanager
def span(name, kind="span", session=None, user=None, tags=(), **attributes):
    try:
        client = tracer()
    except Exception:
        logging.warning("Langfuse disabled: check tracing extra and configuration")
        client = None
    if client is None:
        yield None
        return
    token = identity.set(identify(name, session, user, tags) if session or not identity.get() else identity.get())
    try:
        with client.start_as_current_span(
            name, attributes=labels(name, kind, attributes), record_exception=False, set_status_on_exception=False
        ) as current:
            try:
                yield current
            except BaseException as exc:
                failed(current, exc)
                raise
    finally:
        identity.reset(token)
