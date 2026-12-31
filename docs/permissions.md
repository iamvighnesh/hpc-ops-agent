# Permissions and data

## What the pod may do

- **In the cluster:** its ClusterRole has one verb, `list`, on nodes, pods, and Kueue's ClusterQueues, LocalQueues, ResourceFlavors and Workloads. It cannot read Secrets, use `exec`, or change anything. Pod specs can hold plain-text environment values, and the role can list those specs, although no tool returns them.
- **On the node:** it runs as user 65532 with a read-only root file system, no Linux capabilities, no privilege escalation and the default seccomp profile, which is meant to fit the `restricted` Pod Security Standard.
- **On the network:** it needs outbound HTTPS to `api.anthropic.com` and the identity provider, and access to PostgreSQL, the Kubernetes API and, where they are set up, Prometheus and OpenCost. The chart ships no NetworkPolicy, because the right one depends on the cluster's network plugin.

`rbac.create: false` leaves the role out when RBAC is managed elsewhere.

The [spot eviction recorder](spot-evictions.md) is a separate workload with its own service account. It can read events and nodes in the whole cluster.

## What leaves the cluster

| Data | Goes to | When |
| --- | --- | --- |
| The question, the agent's prompt and the tool results | Anthropic API | For each question. The results name clusters, nodes, pools, namespaces, workloads and costs |
| Sign-in requests and token renewal | The identity provider, from the browser | When sign-in is on |
| Requests for the provider's discovery document and signing keys | The identity provider, from the API | When sign-in is on |
| Traces with span names, timings and token counts | The configured OTLP endpoint | Only when [tracing](tracing.md) is on. Prompts and answers are not in them |

The fleet sweep makes no model calls, so the fleet view alone sends nothing to Anthropic.

## What is stored

Every question leaves a [run record](reference/run-record.md) with the question, the answer and each tool result. It stays in the pod or in PostgreSQL. Everyone who can sign in can read every recorded run.

With sign-in on, a record holds an opaque `userId`, never a name or the provider's own id. A signed-in person can erase their own runs in Settings, and `hpc-ops runs erase` does the same for them. `--no-record` turns recording off.

## What limits the agent

| Limit | Enforced by |
| --- | --- |
| No writes to a cluster | There is no such tool, and the ClusterRole has no such verb |
| Only the clusters in a question's scope | The MCP server, which does not load the others |
| No access without a token when sign-in is on | The API, on every endpoint except health and the sign-in settings |
| Off-topic questions are declined | The agent's prompt, which is a weaker guarantee than the limits above. [Evals](evals.md) test it |

An answer can still be wrong, and a command in it can still be harmful. A person should read a command before running it.
