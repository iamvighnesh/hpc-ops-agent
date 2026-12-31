# Asking questions

A question can be asked in the web UI, with `hpc-ops ask`, or through the [HTTP API](reference/http-api.md). All three run the same agent and leave the same [run record](reference/run-record.md).

![An answer in the web UI, with a table of evidence](images/answer.png)

## Questions that work well

| Question | What the agent reads |
| --- | --- |
| Why is rl-sweep-1 still pending? | The queue's quota and policy, the job's request, free GPUs on Ready nodes |
| Where are we wasting GPU money? | Utilisation for each workload, cost for each namespace, idle capacity |
| Which spot pools are at risk today? | Eviction notices for each pool, and the nodes left in it |
| Which nodes are not ready, and does it matter? | Node readiness, GPUs on those nodes, pending work |
| Can finetune-f and eval-g run at the same time? | Free quota in each flavor, added up for both jobs |

A name helps. A question with a job, queue, pool or namespace in it needs fewer tool calls than a general one.

## Scoping to clusters

A question covers every cluster unless it is scoped. In the web UI, the cluster chip under the question box opens the picker, and the choice stays until it is changed or the page reloads. On the command line, `--cluster` does the same and can be repeated:

```bash
cd agent
uv run hpc-ops ask "Where are we wasting GPU money?" \
  --clusters ../mcp-server/fleet.example.yaml --cluster train-uksouth
```

The scope is enforced by the MCP server, not by the prompt: a cluster outside it is not loaded, so the agent cannot read it.

## Reading an answer

- **The cause comes first**, then the evidence as a table, list, chart or diagram.
- **Figures name their time window.** Cost covers whole past days, utilisation the last hour, and queues and nodes the moment of the call.
- **Commands are for a person to run.** A kubectl command without `--context` carries a warning in the web UI, because it would run against the current context.
- **Simulated clusters are named as simulated.**

Each question is a separate run. Earlier answers are not sent with a new question, so a follow-up has to name the job or cluster again.

## What it does not answer

The agent declines questions that are not about the clusters or how to operate them, and answers only the cluster part of a mixed question. Concept questions that help operate a cluster, such as what `kubectl drain` does, are in scope.

It also cannot answer from data that no tool returns: logs, pod events, network and storage performance, and whether each pod of a job fits on one node.

## Single and multi-agent mode

Single mode is the default. `--mode multi`, or the mode chip in the web UI, hands the question to an orchestrator with two specialists. [Single and multi-agent](agent-modes.md) compares them.

## Past questions

**Chats** in the web UI lists every recorded run, with a search over questions and cluster names. Opening one shows the recorded answer, each tool call with its output, and the run's settings. **Ask again** starts a new run with the same question, mode and clusters.
