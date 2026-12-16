package fake_test

import (
	"context"
	"strings"
	"testing"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend/fake"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/scenarios"
)

// spotYAML is a valid scenario with one spot and one on-demand pool,
// for cases that only add spotEvictions.
const spotYAML = `name: x
asOf: 2026-12-15T09:00:00Z
cluster:
  pools:
  - name: spot
    nodeCount: 2
    spot: true
  - name: od
    nodeCount: 1
nodePools:
- name: spot
  spot: true
  nodes: 2
  readyNodes: 2
- name: od
  nodes: 1
  readyNodes: 1
`

// queueYAML is a valid scenario with one ClusterQueue of 8 GPUs and an
// open workloads list, so each case appends one or two workloads.
const queueYAML = `name: x
asOf: 2026-12-15T09:00:00Z
cluster:
  nodeCount: 1
clusterQueues:
- name: q
  gpuQuota: 8
workloads:
`

// costYAML is a valid scenario with an open costs list.
const costYAML = `name: x
asOf: 2026-12-15T09:00:00Z
cluster:
  nodeCount: 1
costs:
`

// usageYAML is a valid scenario with one admitted 4-GPU workload in a pool
// that allocates 4 GPUs, and an open gpuUsage list.
const usageYAML = `name: x
asOf: 2026-12-15T09:00:00Z
cluster:
  pools:
  - name: gpu
    nodeCount: 1
    gpus: 8
nodePools:
- name: gpu
  nodes: 1
  readyNodes: 1
  gpuCapacity: 8
  gpuAllocated: 4
clusterQueues:
- name: q
  gpuQuota: 8
workloads:
- {name: w, workloadName: job-w-1, namespace: ns, clusterQueue: q, status: admitted, gpus: 4, createdAt: 2026-12-15T08:00:00Z, admittedAt: 2026-12-15T08:01:00Z}
gpuUsage:
`

func TestParse(t *testing.T) {
	tests := []struct {
		name    string
		yaml    string
		wantErr string
	}{
		{name: "minimal valid", yaml: "name: tiny\nasOf: 2026-12-15T09:00:00Z\ncluster:\n  nodeCount: 1\n"},
		{name: "missing asOf", yaml: "name: x\ncluster:\n  nodeCount: 1\n", wantErr: "asOf is required"},
		{name: "missing name", yaml: "cluster:\n  nodeCount: 1\n", wantErr: "name is required"},
		{name: "unknown field", yaml: "name: x\ncluster:\n  nodeCuont: 1\n", wantErr: "unknown field"},
		{name: "wrong type", yaml: "name: x\ncluster:\n  nodeCount: many\n", wantErr: "parse scenario"},
		{
			name:    "pool missing from nodePools",
			yaml:    "name: x\ncluster:\n  pools:\n  - name: gpu\n    nodeCount: 2\n",
			wantErr: "cluster lists 1 pools but nodePools lists 0",
		},
		{
			name:    "summary and detail disagree",
			yaml:    "name: x\ncluster:\n  pools:\n  - name: gpu\n    nodeCount: 2\nnodePools:\n- name: gpu\n  nodes: 3\n  readyNodes: 3\n",
			wantErr: "does not match cluster summary",
		},
		{
			name:    "more ready nodes than nodes",
			yaml:    "name: x\ncluster:\n  pools:\n  - name: gpu\n    nodeCount: 2\nnodePools:\n- name: gpu\n  nodes: 2\n  readyNodes: 3\n",
			wantErr: "readyNodes 3 exceeds nodes 2",
		},
		{
			name:    "not-ready node missing",
			yaml:    "name: x\nasOf: 2026-12-15T09:00:00Z\nnodePools:\n- {name: gpu, nodes: 2, readyNodes: 1}\n",
			wantErr: "notReadyNodes lists 0 nodes, want nodes - readyNodes = 1",
		},
		{
			name: "not-ready node over pool GPUs",
			yaml: "name: x\nasOf: 2026-12-15T09:00:00Z\nnodePools:\n- name: gpu\n  nodes: 1\n  gpuCapacity: 8\n" +
				"  notReadyNodes:\n  - {name: gpu-1, reason: KubeletNotReady, since: 2026-12-15T08:00:00Z, gpuCapacity: 16}\n",
			wantErr: "notReadyNodes GPUs exceed",
		},
		{
			name:    "eviction in on-demand pool",
			yaml:    spotYAML + "spotEvictions:\n- pool: od\n  node: od-1\n  time: 2026-12-15T08:00:00Z\n",
			wantErr: `pool "od" is not a spot pool`,
		},
		{
			name:    "eviction after asOf",
			yaml:    spotYAML + "spotEvictions:\n- pool: spot\n  node: spot-1\n  time: 2026-12-15T10:00:00Z\n",
			wantErr: "not after asOf",
		},
		{
			name:    "workload in unknown queue",
			yaml:    queueYAML + "- {name: a, clusterQueue: nope, status: pending, createdAt: 2026-12-15T08:00:00Z}\n",
			wantErr: `unknown clusterQueue "nope"`,
		},
		{
			name:    "unknown status",
			yaml:    queueYAML + "- {name: a, clusterQueue: q, status: running, createdAt: 2026-12-15T08:00:00Z}\n",
			wantErr: `status "running"`,
		},
		{
			name:    "admitted without admittedAt",
			yaml:    queueYAML + "- {name: a, clusterQueue: q, status: admitted, gpus: 1, createdAt: 2026-12-15T08:00:00Z}\n",
			wantErr: "admittedAt must be between",
		},
		{
			name: "admitted over quota",
			yaml: queueYAML +
				"- {name: a, clusterQueue: q, status: admitted, gpus: 6, createdAt: 2026-12-15T08:00:00Z, admittedAt: 2026-12-15T08:01:00Z}\n" +
				"- {name: b, clusterQueue: q, status: admitted, gpus: 6, createdAt: 2026-12-15T08:00:00Z, admittedAt: 2026-12-15T08:01:00Z}\n",
			wantErr: "admitted gpus 12 exceed gpuQuota 8",
		},
		{
			name:    "unknown queueing strategy",
			yaml:    "name: x\nasOf: 2026-12-15T09:00:00Z\nclusterQueues:\n- {name: q, queueingStrategy: FIFO}\n",
			wantErr: `queueingStrategy "FIFO" must be`,
		},
		{
			name:    "unknown preemption policy",
			yaml:    "name: x\nasOf: 2026-12-15T09:00:00Z\nclusterQueues:\n- {name: q, withinQueuePreemption: Always}\n",
			wantErr: `withinQueuePreemption "Always" must be`,
		},
		{
			name:    "missing workloadName",
			yaml:    queueYAML + "- {name: a, clusterQueue: q, status: pending, createdAt: 2026-12-15T08:00:00Z}\n",
			wantErr: "workloads[0]: workloadName is required",
		},
		{
			name: "duplicate workloadName",
			yaml: queueYAML +
				"- {name: a, workloadName: job-a-1, namespace: ns, clusterQueue: q, status: pending, createdAt: 2026-12-15T08:00:00Z}\n" +
				"- {name: b, workloadName: job-a-1, namespace: ns, clusterQueue: q, status: pending, createdAt: 2026-12-15T08:00:00Z}\n",
			wantErr: `duplicate workloadName "job-a-1" in namespace "ns"`,
		},
		{
			name:    "cost date not midnight",
			yaml:    costYAML + "- {date: 2026-12-14T12:00:00Z, namespace: a, gpuCost: 1}\n",
			wantErr: "date must be midnight UTC",
		},
		{
			name:    "negative cost",
			yaml:    costYAML + "- {date: 2026-12-14T00:00:00Z, namespace: a, cpuCost: -1}\n",
			wantErr: "must not be negative",
		},
		{
			name: "duplicate cost entry",
			yaml: costYAML +
				"- {date: 2026-12-14T00:00:00Z, namespace: a, gpuCost: 1}\n" +
				"- {date: 2026-12-14T00:00:00Z, namespace: a, gpuCost: 2}\n",
			wantErr: `duplicate entry for "a" on 2026-12-14`,
		},
		{
			name:    "usage for unknown workload",
			yaml:    usageYAML + "- {namespace: ns, workload: nope, pool: gpu, gpus: 4, avgUtilPercent: 50}\n",
			wantErr: "ns/nope is not an admitted workload",
		},
		{
			name:    "usage gpus mismatch",
			yaml:    usageYAML + "- {namespace: ns, workload: w, pool: gpu, gpus: 2, avgUtilPercent: 50}\n",
			wantErr: "gpus 2 do not match workload's 4",
		},
		{
			name:    "percentage over 100",
			yaml:    usageYAML + "- {namespace: ns, workload: w, pool: gpu, gpus: 4, avgUtilPercent: 120}\n",
			wantErr: "between 0 and 100",
		},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			_, err := fake.Parse([]byte(tc.yaml))
			if tc.wantErr == "" {
				if err != nil {
					t.Fatalf("unexpected error: %v", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error = %v, want it to contain %q", err, tc.wantErr)
			}
		})
	}
}

// TestParseQueueDefaults checks that a queue without policies gets Kueue's
// defaults: BestEffortFIFO and no preemption within the queue.
func TestParseQueueDefaults(t *testing.T) {
	b, err := fake.Parse([]byte(queueYAML))
	if err != nil {
		t.Fatal(err)
	}
	queues, err := b.ClusterQueues(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	q := queues[0]
	if q.QueueingStrategy != backend.BestEffortFIFO || q.WithinQueuePreemption != backend.PreemptNever {
		t.Errorf("policies = %q, %q; want %q, %q",
			q.QueueingStrategy, q.WithinQueuePreemption, backend.BestEffortFIFO, backend.PreemptNever)
	}
}

// TestEmbeddedScenariosParse guards every scenario file shipped in the binary.
func TestEmbeddedScenariosParse(t *testing.T) {
	names := scenarios.Names()
	if len(names) == 0 {
		t.Fatal("no embedded scenarios found")
	}
	for _, name := range names {
		t.Run(name, func(t *testing.T) {
			data, err := scenarios.Read(name)
			if err != nil {
				t.Fatal(err)
			}
			b, err := fake.Parse(data)
			if err != nil {
				t.Fatal(err)
			}
			summary, err := b.ClusterSummary(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			if summary.NodeCount == 0 {
				t.Errorf("scenario %q has no nodes", name)
			}
		})
	}
}
