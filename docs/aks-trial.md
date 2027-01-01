# Try it on AKS

`deploy/aks.sh` runs the published release on a small AKS cluster with one normal node, spot nodes and no GPUs. It checks what kind cannot: a real eviction notice from Azure, and real Azure prices.

```bash
az login
bash deploy/aks.sh check
bash deploy/aks.sh up
bash deploy/aks.sh report
bash deploy/aks.sh evict
bash deploy/aks.sh report
bash deploy/aks.sh down
```

`check` creates nothing. `up` creates the cluster, `report` saves what the tools return, `evict` asks Azure to evict one spot node, and `down` deletes everything.

## Before starting

- **Cost:** the nodes, disks, load balancer and public IP address cost money from `up` until `down`, which deletes the resource group and everything in it.
- **Subscription:** spot nodes need a standard pay-as-you-go, Enterprise Agreement, sponsored or partner subscription. Visual Studio, dev/test and free-credit subscriptions do not offer them. `check` creates nothing and reports the offer and the quota.
- **Little quota:** `aks.sh sizes` lists the sizes for the normal node that the subscription has quota for. `SYSTEM_SIZE`, `SPOT_SIZE`, `SPOT_NODES` and `LOCATION` change the cluster, for example `SPOT_NODES=1 bash deploy/aks.sh up`. One spot node is enough. `up` needs the same settings each time.
- **After an eviction:** AKS does not replace the node. Another `up` scales the spot pool back to `SPOT_NODES`.
- **Cost data:** `get_cost_summary` fails until the cluster has run past midnight UTC, because it reports whole past days.
- **Kubeconfig and evidence:** both go to `~/hpc-ops-aks`, so the usual kubeconfig is left alone.

## What an earlier run found

The [results of the run on 30 December 2026](results/aks-2026-12-30.md) include the raw output. That cluster had no GPUs, and neither does this one, so the script does not test GPU utilisation. [Try it on a GPU](scaleway-trial.md) does.
