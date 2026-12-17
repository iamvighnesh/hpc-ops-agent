"""OpenTelemetry tracing for agent runs, following the GenAI semantic conventions.

Each run produces one trace: an invoke_agent span with a chat span per model call and an
execute_tool span per tool call. Prompts and answers are not put on spans; the run
record holds them, and gen_ai.conversation.id on the agent span is the run's runId.

Tracing is off unless an OTLP endpoint is configured, so tests and normal runs export
nothing. The GenAI conventions are still in development; attribute names are defined
here rather than imported, because the Python semconv package now marks them deprecated
after they moved to their own repository.
"""

import os
from collections.abc import Mapping

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from hpc_ops import __version__

AGENT_NAME = "hpc-ops"

# GenAI semantic convention attributes.
OPERATION_NAME = "gen_ai.operation.name"
PROVIDER_NAME = "gen_ai.provider.name"
AGENT_NAME_ATTR = "gen_ai.agent.name"
CONVERSATION_ID = "gen_ai.conversation.id"
REQUEST_MODEL = "gen_ai.request.model"
RESPONSE_MODEL = "gen_ai.response.model"
RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"
USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
USAGE_CACHE_READ_INPUT_TOKENS = "gen_ai.usage.cache_read.input_tokens"
USAGE_CACHE_CREATION_INPUT_TOKENS = "gen_ai.usage.cache_creation.input_tokens"
TOOL_NAME = "gen_ai.tool.name"
TOOL_CALL_ID = "gen_ai.tool.call.id"
ERROR_TYPE = "error.type"

# Attributes of our own, for what the conventions do not cover.
OUTCOME = "hpc_ops.outcome"
TURNS = "hpc_ops.turns"

ENDPOINT_VARIABLES = ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")


def build_tracer_provider(env: Mapping[str, str] = os.environ) -> TracerProvider | None:
    """Return a provider that exports over OTLP/HTTP, or None if no endpoint is set.

    The exporter reads the endpoint and headers from the standard OTEL_EXPORTER_OTLP_*
    variables itself, for example OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318.
    """
    if not any(env.get(name) for name in ENDPOINT_VARIABLES):
        return None
    resource = Resource.create({"service.name": AGENT_NAME, "service.version": __version__})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    return provider
