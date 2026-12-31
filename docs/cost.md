# Cost

`get_cost_summary` reads [OpenCost](https://opencost.io/), which must already run in or next to the cluster with its own Prometheus. The chart does not install it.

## Set it up

```yaml
clusters:
  - name: train-uksouth
    backend: kube
    opencost:
      url: http://opencost.opencost.svc:9003
```

| Setting | Meaning |
| --- | --- |
| `url` | Base URL of the OpenCost API, port 9003 by default. The UI on port 9090 does not work |
| `tokenFile` | Optional file with a bearer token, for an API behind a proxy that asks for one. Needs an `https` URL. The chart mounts the Secret named in `opencostTokenSecret` at `/etc/hpc-ops/opencost-tokens` |
| `cluster` | Optional OpenCost cluster ID. Needed only when one OpenCost covers several clusters; without it the tool then fails instead of adding their costs together |

## What the figures mean

- **Estimates, not a bill:** OpenCost multiplies resource use by the prices it is set up with. By default those are on-demand list prices, so negotiated discounts and reservations may be missing. The tool passes this on in its `note`.
- **GPU prices:** these deserve a check before anyone relies on the total, because GPUs dominate it. `gpuCost` divided by the GPU hours of a day should give the price that is really paid per GPU hour. OpenCost's custom pricing settings correct it.
- **Currency:** the tool reports USD. OpenCost does not say which currency its prices are in, so it must be set up with USD prices.
- **Days:** whole UTC days before today. A day when OpenCost was installed or down for some hours counts as a day with data, although its cost is too low.
- **Idle:** the cost of capacity that no pod requested, in the namespace `__idle__`. OpenCost charges a pod for the larger of what it requests and what it uses, so a pod that holds a GPU without using it is not idle here. GPU utilisation shows that.
- **Network:** includes load balancers.
- **New nodes:** OpenCost 1.122.0 can list a new node twice, once without its cloud ID, and add a price for it that does not depend on running time. In the [AKS run](results/aks-2026-12-30.md#the-cost-of-the-day), such an entry added 0.13 USD. This is reported as [opencost/opencost#4637](https://github.com/opencost/opencost/issues/4637). It matters on short-lived clusters and on pools whose nodes are replaced often.
- **Left out:** the managed control plane's fee and anything outside the cluster, such as storage accounts and egress that OpenCost is not set up to measure.

A request for many days on a large cluster can take a while, because OpenCost computes each day from Prometheus. The tool gives up after two minutes.
