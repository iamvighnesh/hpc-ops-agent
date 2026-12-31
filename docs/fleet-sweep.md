# Fleet sweep

The fleet view comes from a sweep that reads every cluster and applies fixed rules. It makes no model calls, so it costs no tokens ([ADR 0003](adr/0003-multi-cluster-and-sweep.md)).

## The rules

| Rule | Severity | Tool |
| --- | --- | --- |
| A pending workload has waited 2 hours or more | High | `get_job_queue` |
| An admitted workload is under 30% GPU utilisation | Medium | `get_gpu_utilization` |
| A spot pool's eviction risk band is high | Medium | `get_spot_eviction_risk` |
| A node pool has NotReady nodes | Medium | `get_nodepool_status` |

The thresholds are judgement calls and are fixed in the code. Each finding carries a suggested question, and **Investigate** asks it, scoped to that cluster. Only then is the model called.

## Cluster health

| Health | Meaning |
| --- | --- |
| `ok` | No findings |
| `warning` | The worst finding is medium |
| `attention` | At least one finding is high |
| `unknown` | A tool failed, so the card cannot be trusted. The tool is listed in `failed` |

A tool that has no data source for a cluster, such as spot eviction risk without its recorder, does not make the cluster `unknown`. It is listed in `notCovered` instead, so a gap is shown and not hidden.

## Timing

The sweep runs when the API starts, and then every five minutes. `hpc-ops serve --sweep-interval SECONDS` changes that, and `--no-sweep` turns it off. In the chart the setting is `sweepIntervalSeconds`.

`GET /api/fleet` returns the latest sweep. It answers 503 with `Retry-After` until the first one ends, and 404 when the sweep is off. The web UI asks once a minute.

Each replica runs its own sweep, so the load on the Kubernetes API grows with the number of replicas and clusters.
