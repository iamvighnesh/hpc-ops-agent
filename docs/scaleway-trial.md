# Try it on a GPU

`deploy/scaleway.sh` runs the published release on a Scaleway Kubernetes cluster with one NVIDIA L4 GPU. It compares the agent's GPU utilisation with `nvidia-smi` and asks the agent two questions.

```bash
scw login
bash deploy/scaleway.sh check
export ANTHROPIC_API_KEY=...
bash deploy/scaleway.sh up
bash deploy/scaleway.sh gpu
bash deploy/scaleway.sh down
```

`check` creates nothing. `up` creates the cluster, `gpu` runs the test in about 25 minutes, and `down` deletes the cluster after asking.

## Before starting

- **Tools:** the [Scaleway CLI](https://www.scaleway.com/en/docs/scaleway-cli/quickstart/), `kubectl`, `helm` and `jq`.
- **Cost:** the node costs money from `up` until `down`. `check` shows its price per hour, before tax. In January 2027 that was about 0.83 EUR. The two questions also use model tokens.
- **Account:** GPU nodes need a validated payment method and a verified identity. The console's Quotas page must allow at least one `L4-1-24G` and one Kapsule cluster in the chosen place.
- **Another zone:** `ZONE` changes where the node runs, for example `ZONE=pl-waw-2` for Warsaw instead of Paris. `up` saves the zone, so later commands use the same one.
- **API key:** `up` stores it in a Secret in the cluster, which `down` deletes.
- **Kubeconfig and evidence:** both go to `~/hpc-ops-scaleway`, so the usual kubeconfig is left alone.

There is no cost source in this test. OpenCost would report Scaleway's prices in euros, and the agent labels costs as US dollars.

## What an earlier run found

The [results of the run on 1 January 2027](results/scaleway-2027-01-01.md) include the raw output.
