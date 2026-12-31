# Single and multi-agent

The agent has two modes. They use the same tools, the same model settings and the same loop, so their runs can be compared.

| | Single | Multi |
| --- | --- | --- |
| Who answers | One agent with all seven tools | An orchestrator with no cluster tools, and two specialists |
| How to choose it | The default | `--mode multi`, the mode chip in the web UI, or `"mode": "multi"` in the API |
| Budget | `--max-turns` model calls | `--max-turns` model calls for each agent |
| Run record | `messages` | `messages` of the orchestrator, and one entry in `subagents` for each specialist run |

## The specialists

```mermaid
flowchart TB
    Q[Question] --> O[Orchestrator]
    O -->|asks| H[cluster-health]
    O -->|asks| W[workload-and-cost]
    H --> HT[get_cluster_summary<br/>get_nodepool_status<br/>get_spot_eviction_risk]
    W --> WT[get_job_queue<br/>get_gpu_utilization<br/>get_cost_summary]
```

Both specialists can also call `list_clusters`. Each one gets a question from the orchestrator and returns a report in Markdown. The orchestrator writes the answer from the reports alone, so it builds commands only from names that a report contains.

## The loop

Each agent runs the same loop, written without a framework ([ADR 0002](adr/0002-no-agent-framework.md)):

1. Send the question, the prompt and the tool definitions to the model.
2. Run the tools that the model asks for. The calls of one turn run at the same time, because every tool is read-only.
3. Send the results back, and repeat until the model answers or `--max-turns` is reached.

## Which one to use

Single mode is the default and the better starting point: it makes fewer model calls, and the recorded [evals](evals.md) grade only single-mode runs. Multi mode keeps the tool sets apart, which makes it useful for comparing the two designs. No comparison of the two has been recorded yet.

## Prompt caching

Prompt caching is on by default. Each model request marks two cache breakpoints with the 5-minute lifetime: one on the system prompt, which caches the tool definitions and the system prompt together, and the automatic breakpoint of the request, which caches the conversation so far. Later turns of the same question then read that prefix from the cache instead of paying the full input price for it. In multi mode each agent has its own system prompt, so each gets its own cache entry. `--no-prompt-cache` sends requests without breakpoints, on `ask` and on `serve`.

The run record's `settings.promptCache` says which way a run went. Its usage, like the `chat` spans, has `cacheReadInputTokens` and `cacheCreationInputTokens`. A cache write costs 1.25 times the input price and a read a fraction of it, so a question that ends after a single model call costs slightly more with caching on.
