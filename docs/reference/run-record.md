# Run record

Every question leaves one JSON record: what was asked, what the agent did, what it answered, and which code produced it. The records feed the Chats view and the [evals](../evals.md).

## Where records go

| Setting | Where |
| --- | --- |
| Default | One line for each run in `runs/runs.jsonl`, in the folder where the command runs. `--record FILE` changes it |
| `HPC_OPS_DATABASE_URL` | [PostgreSQL](../postgres-hosting.md) |
| `--no-record` | Nowhere |

A run that ends in an error, or that the person stops, leaves no record.

## Fields

| Field | Meaning |
| --- | --- |
| `schemaVersion` | 2. Version 1 had no `mode` and no `subagents` |
| `runId` | UUID of the run, also on its trace |
| `startedAt`, `durationSeconds` | Start in UTC, and how long the run took |
| `agentVersion`, `agentCommit`, `agentDirty` | The code that ran. `agentDirty` says whether the checkout had uncommitted changes, and is `null` in a container |
| `promptSha256` | Hash of the prompt, so runs with different prompts are not mixed up |
| `mode` | `single` or `multi` |
| `userId` | Opaque id of the signed-in person, or `null` ([Who asked each run](../sign-in.md#who-asked-each-run)) |
| `settings` | `model`, `effort`, `promptCache`, `backend`, `scenario`, `clusterName`, `clusters` and `maxTurns` |
| `question` | The question as asked |
| `outcome` | `answered`, `refused`, `max_tokens`, `turn_limit` or `other` |
| `turns` | Number of model calls. In multi mode, of the orchestrator |
| `answer` | The answer, in Markdown |
| `usage` | `inputTokens`, `outputTokens`, `cacheReadInputTokens` and `cacheCreationInputTokens`, added up over all agents |
| `messages` | Every model turn and tool result in order |
| `subagents` | In multi mode, each specialist run with its question, answer, usage and messages |

This is the start of a real record of a simulated cluster:

```json
{
  "schemaVersion": 2,
  "runId": "86f631eb-185a-41ec-860f-45606b7ffaf5",
  "startedAt": "2026-12-22T21:07:12+00:00",
  "durationSeconds": 37.432,
  "agentVersion": "0.13.0",
  "agentCommit": "b0ce8da",
  "agentDirty": false,
  "promptSha256": "8842002a137b0c8b0bba4f9cc49e73624a6ffc95e164a23a594862730d8ba639",
  "mode": "single",
  "settings": {
    "model": "claude-opus-5-5",
    "effort": "high",
    "promptCache": true,
    "backend": "fake",
    "scenario": "default",
    "clusterName": null,
    "clusters": null,
    "maxTurns": 10
  },
  "question": "Why is rl-sweep-1 still pending?",
  "outcome": "answered",
  "turns": 4
}
```

## Export

`hpc-ops runs export` writes every run as JSON Lines, oldest first, from PostgreSQL when `HPC_OPS_DATABASE_URL` is set and from the `--record` file otherwise:

```bash
uv run hpc-ops runs export --output runs-export.jsonl
```

Records from PostgreSQL hold the same values, but their keys come back in a different order, because `jsonb` does not keep key order.

## Import into PostgreSQL

```bash
HPC_OPS_DATABASE_URL=postgresql://... uv run hpc-ops runs import runs/runs.jsonl
```

Runs that are already in the database are skipped, so the import can be repeated. If the database refuses any record, nothing is added.

## Erase one person's runs

A signed-in person can erase their own runs in Settings. The command does it for them, from the issuer (the `iss` claim of their token) and the subject: the `oid` claim when the token has one, as Microsoft Entra ID tokens do, otherwise `sub`. Without `--yes` it only counts the runs:

```bash
uv run hpc-ops runs erase --issuer https://login.microsoftonline.com/TENANT_ID/v2.0 --subject SUBJECT
uv run hpc-ops runs erase --issuer https://login.microsoftonline.com/TENANT_ID/v2.0 --subject SUBJECT --yes
```

The command finds the `userId` with the same key as the API, from `HPC_OPS_USER_KEY_FILE` or beside `--record`, and never creates a key. Exports, eval fixtures and database backups taken earlier keep their copies.
