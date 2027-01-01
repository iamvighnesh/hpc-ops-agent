# Engagement brief: GPU fleet operations at Contoso Research

> **Mock engagement.** Contoso Research is a fictional company, and no real customer took part. This brief shows how hpc-ops-agent would be scoped, deployed and measured in a customer engagement. Cluster names and numbers come from the simulated fleet in [mcp-server/fleet.example.yaml](../mcp-server/fleet.example.yaml). Targets marked as targets are assumptions to agree with the customer, not results.

## Situation

Contoso Research trains and serves models on five AKS clusters in three Azure regions. Kueue admits batch jobs into quota-limited ClusterQueues, and two of the clusters run large spot GPU pools.

| Cluster | Purpose | What the platform team sees there |
| --- | --- | --- |
| `train-uksouth` | Training | Jobs pending behind quota while GPUs sit idle on another team's job |
| `research-eastus` | Research sweeps | A long Kueue backlog |
| `batch-northeurope` | Batch on spot | Waves of spot evictions |
| `infer-westeurope` | Inference | Serving replicas sized for peak, idle off-peak |
| `dev-uksouth` | Development | Little activity |

A platform team of four supports about sixty researchers. Two questions take most of that team's time:

1. "Why is my job still pending?" Each one means reading Kueue Workloads, ClusterQueue quota, node pool health and sometimes spot history across clusters.
2. "Where are we wasting GPU money?" Finance asks every month, and the answer is put together by hand from Prometheus and the cost tool.

## Discovery

| Question asked | What was heard | What it changed |
| --- | --- | --- |
| Who asks the questions, and where? | Researchers in a Slack channel; finance by email once a month | The first users are the platform team, not researchers. Researchers come in phase 2 |
| What does a good answer contain? | The cause, the numbers behind it, and what to do next. "Not a guess dressed as a fact" | Answers must say what the data cannot show. This became an eval criterion |
| May the tool change anything in a cluster? | No. Change control applies to every write | Read-only tools only; suggested commands come with a read-only check first |
| Which identity provider? | Microsoft Entra ID, with conditional access | Sign-in through OpenID Connect against Entra; no shared links |
| Can cluster data leave the tenant? | Job, namespace and node names may go to an approved model provider; no user names | A data review before the pilot; run records store a keyed hash of the user, not names |
| What already runs in the clusters? | Kueue, Prometheus with dcgm-exporter, OpenCost on two clusters | Utilisation works on day one; cost covers two clusters until OpenCost is rolled out to the rest |
| How would success be judged? | Fewer pending-job tickets reaching the team, and a monthly cost answer that finance trusts | Measurable success criteria below |

## Problem statement

The platform team spends hours each week answering the same two kinds of question by hand. The data needed to answer them already exists in Kubernetes, Kueue, Prometheus and OpenCost, but it is spread across five clusters and four tools.

## Success criteria

| Criterion | Measure | Target |
| --- | --- | --- |
| Faster answers to pending-job questions | Time from question to a correct cause, measured on 20 real tickets | Under 2 minutes, from a baseline to be measured in week 1 |
| Correct answers | Share of recorded runs that pass the golden cases built from Contoso's own questions | 90% or more, with every failure explained |
| No changes to clusters | Write verbs in the service account's RBAC | None, checked in CI and in the deployment test |
| Honest cost answers | Cost answers that label OpenCost figures as estimates | Every one |
| Adoption | Platform engineers using it for pending-job triage at the end of the pilot | 3 of 4 |

## Scope

In scope for the pilot:

- The read-only agent and web UI on one non-production cluster, then on all five.
- The two question types above, plus the fleet sweep that suggests questions without model calls.
- Golden eval cases built from Contoso's real tickets, graded in [agent-evals](https://github.com/iamvighnesh/agent-evals).

Out of scope:

- Any action that changes a cluster, including suspending jobs or changing quota.
- A Slack bot. The web UI comes first; Slack is phase 2 if the pilot succeeds.
- Reconciling OpenCost estimates with the Azure bill.

## Fit in Contoso's stack

| Need | Contoso already has | How hpc-ops-agent uses it |
| --- | --- | --- |
| Runtime | AKS | One container image and a Helm chart ([Install with Helm](deployment.md)) |
| Identity | Microsoft Entra ID | OpenID Connect sign-in; every API call needs a token ([Sign-in](sign-in.md)) |
| Cluster state | Kubernetes API, Kueue | A service account that can only `list` nodes, pods and Kueue objects |
| GPU utilisation | Prometheus with dcgm-exporter | PromQL queries, per cluster |
| Cost | OpenCost on two clusters | The allocation API; figures labelled as estimates |
| Spot evictions | Nothing records them today | A small recorder that turns Kubernetes events into Prometheus series. History starts when it is installed |
| Run history | Azure Database for PostgreSQL | Run records in PostgreSQL through `HPC_OPS_DATABASE_URL` ([Run records in PostgreSQL](postgres-hosting.md)) |
| Tracing | An OpenTelemetry collector | Traces from the agent into the MCP server |
| Model | An approved Anthropic API account | The only provider implemented so far |

## Security and data review

- **Read-only access.** The ClusterRole has only `list` on nodes, pods and Kueue objects. The spot recorder has its own service account that can watch events.
- **Reachability.** With sign-in off, the app listens only inside its pod and is reached by `kubectl port-forward`. With sign-in on, it is reached through the Service or an Ingress, and every call needs a token.
- **Data sent to the model.** Tool results: job, namespace and node names, GPU counts, utilisation and cost figures. No secrets, logs or user names.
- **Stored data.** Run records hold the question, tool calls, tool results and the answer, with a keyed hash of the user's issuer and subject in place of an identity.
- **Supply chain.** The image and chart are published to GitHub's container registry but not signed yet. Contoso would mirror them into its own registry.

## Delivery plan

| Week | Work | Exit criterion |
| --- | --- | --- |
| 1 | Measure the baseline on 20 recent tickets. Install on one non-production cluster with sign-in, utilisation and cost. Install the spot recorder | The deployment test passes; the team can ask its first question |
| 2 | Turn the 10 most common tickets into golden cases. Record runs and grade them. Fix the prompt or tools where runs fail | Graded results shared with the team, failures included |
| 3 | Roll out to all five clusters. The platform team uses it for live tickets | Success criteria measured and reported |
| 4 | Read-out: results against each criterion, open risks, and a go or no-go for phase 2 | A written decision |

## Risks

| Risk | Mitigation |
| --- | --- |
| A wrong answer sends an engineer down the wrong path | Answers cite tool numbers and state what the data cannot show; golden cases catch regressions before each upgrade |
| Spot history is empty at first | Answers say how many hours of data exist; the first week's spot answers are treated as low confidence |
| OpenCost prices differ from the Azure bill | Cost answers are labelled estimates; reconciling with the bill is out of scope |
| A long answer is cut off by the Ingress | Raise the Ingress request timeout; the API sends keep-alives while it works |
| The model provider is unavailable or changes behaviour | Pinned model versions; golden cases re-run before any model change |

## Open questions for Contoso

1. Who owns the approved model provider account, and what data processing terms apply?
2. Which Ingress controller runs in front of AKS, and what request timeout does it enforce?
3. Can OpenCost run on the three clusters that lack it before week 3?
4. Who signs off the read-out in week 4?

## What exists today and what this brief assumes

| Item | Status |
| --- | --- |
| Read-only MCP server, agent, web UI, sign-in, Helm chart | Built and tested on local kind clusters and in CI |
| Utilisation, cost and spot evictions from real data sources | Built; tested on kind with simulated GPU nodes. Spot evictions and node prices also tested on a small AKS cluster, and GPU utilisation on one real NVIDIA L4 |
| Golden eval cases and a calibrated judge | Built for two questions on simulated data |
| Contoso, its clusters, tickets and targets | Fictional |
| Baseline times, adoption and other pilot results | Not measured: no pilot has run |
