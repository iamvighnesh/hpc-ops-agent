# 2. Hand-written agent loop instead of an agent framework

Date: 2026-12-14

## Status

Accepted

## Context

The agent service needs an orchestrator, two sub-agents, tool calls over MCP, and model calls to at least two providers. Agent frameworks such as LangGraph, Google ADK, CrewAI and the providers' own agent SDKs offer these features out of the box.

Three requirements make the choice matter:

- `agent-evals` must compare two model providers on identical agent logic, so the loop cannot favour one provider.
- Every step (plan, delegate, tool call, model call) must appear as an OpenTelemetry span and in the JSON Lines run record, with full control over attribute names.
- The project is a learning and portfolio exercise, so the control flow of a tool-using agent should be visible in the code, not hidden behind a framework.

## Decision

The agent loop is written by hand in plain Python, with no agent framework. It consists of:

1. A `ModelClient` protocol with one method for a chat turn that may return tool calls, and one adapter per provider.
2. A loop that sends messages, executes returned tool calls through the MCP client, appends results, and stops on a final answer or a step limit.
3. An orchestrator that calls each sub-agent as a tool, so delegation uses the same mechanism as any other tool call.

## Options considered

| Option                     | Why not chosen                                                                                                                                                        |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| LangGraph                  | Mature graph model and checkpointing, but adds a large abstraction for a two-level hierarchy, and its tracing conventions would need to be mapped onto the run record |
| Google ADK                 | Named in some FDE postings, but leans towards Google's model and deployment stack, which conflicts with the provider-agnostic requirement                             |
| A provider's own agent SDK | Best support for that provider's features, but makes the two-model comparison uneven by design                                                                        |
| CrewAI                     | Role-based abstraction fits less well than explicit delegation through tool calls                                                                                     |

## Consequences

- Positive: the whole loop fits in a few hundred lines that can be read and explained in an interview; tracing and run records have exactly the shape `agent-evals` needs; adding a provider means adding one adapter.
- Negative: features a framework provides for free (retries, streaming helpers, checkpointing, parallel tool calls) must be written when needed; the project shows less direct experience with a named framework.
- Revisit when: the agent needs durable multi-step state, human-in-the-loop pauses longer than one request, or more than about five sub-agents. A thin adapter that runs the same tools under one framework is a possible later exercise.
