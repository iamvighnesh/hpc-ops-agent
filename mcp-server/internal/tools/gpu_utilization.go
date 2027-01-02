package tools

import (
	"cmp"
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/clusters"
)

// underutilizedPercent flags workloads that hold GPUs but barely use them.
// A judgement call for this demo; tune it per cluster.
const underutilizedPercent = 30

// GPUUtilizationInput optionally narrows the result to one namespace.
type GPUUtilizationInput struct {
	ClusterArg
	Namespace string `json:"namespace,omitempty" jsonschema:"namespace to report on; omit for all namespaces"`
}

// WorkloadGPUUtilization is one workload's GPU use.
type WorkloadGPUUtilization struct {
	Namespace            string  `json:"namespace"`
	Workload             string  `json:"workload"`
	Pool                 string  `json:"pool"`
	GPUs                 int     `json:"gpus"`
	AvgUtilPercent       float64 `json:"avgUtilPercent"`
	AvgMemoryUsedPercent float64 `json:"avgMemoryUsedPercent"`
	IdleGPUEquivalents   float64 `json:"idleGpuEquivalents"`
	Underutilized        bool    `json:"underutilized"`
}

// UnmeasuredGPUs is a workload that holds GPUs without an average for them.
type UnmeasuredGPUs struct {
	Namespace string `json:"namespace"`
	Workload  string `json:"workload"`
	Pool      string `json:"pool"`
	GPUs      int    `json:"gpus"`
	// JustStarted tells a workload that is too new from one without metrics.
	JustStarted bool `json:"justStarted,omitempty"`
}

// GPUUtilizationOutput summarises GPU use, most wasted GPU capacity first.
type GPUUtilizationOutput struct {
	ClusterField
	AsOf                      time.Time                `json:"asOf"`
	WindowMinutes             int                      `json:"windowMinutes"`
	AllocatedGPUs             int                      `json:"allocatedGpus"`
	AvgUtilPercent            float64                  `json:"avgUtilPercent"`
	IdleGPUEquivalents        float64                  `json:"idleGpuEquivalents"`
	UnderutilizedBelowPercent float64                  `json:"underutilizedBelowPercent"`
	Workloads                 []WorkloadGPUUtilization `json:"workloads"`
	// Unmeasured is left out when every allocated GPU has an average.
	Unmeasured []UnmeasuredGPUs `json:"unmeasured,omitempty"`
}

func addGPUUtilization(s *mcp.Server, reg *clusters.Registry) {
	mcp.AddTool(s, &mcp.Tool{
		Name: "get_gpu_utilization",
		Description: "Return how much of their allocated GPUs each workload actually uses, averaged over the last hour (or since two minutes after it started, if later) from DCGM metrics: " +
			"GPU utilisation and memory used, idle GPU-equivalents (gpus x (1 - utilisation)), and an underutilized flag below 30%. " +
			"Totals give allocated GPUs, GPU-weighted average utilisation and total idle GPU-equivalents. " +
			"If present, unmeasured lists workloads that hold GPUs but have no average: their use is unknown, not zero, " +
			"and justStarted marks those that started too recently to measure, so ask again a few minutes later; " +
			"allocatedGpus and every other total leave unmeasured workloads out. " +
			"Workloads are ordered by idle GPU-equivalents, highest first. Pass a namespace to get one namespace.",
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true},
	}, forCluster(reg, gpuUtilizationHandler))
}

func gpuUtilizationHandler(b backend.Backend) mcp.ToolHandlerFor[GPUUtilizationInput, GPUUtilizationOutput] {
	return func(ctx context.Context, _ *mcp.CallToolRequest, in GPUUtilizationInput) (*mcp.CallToolResult, GPUUtilizationOutput, error) {
		usage, err := b.GPUUsage(ctx)
		if err != nil {
			return nil, GPUUtilizationOutput{}, fmt.Errorf("read gpu usage: %w", err)
		}
		if in.Namespace != "" {
			usage, err = filterNamespace(usage, in.Namespace)
			if err != nil {
				return nil, GPUUtilizationOutput{}, err
			}
		}

		out := GPUUtilizationOutput{
			AsOf:                      b.Now(),
			WindowMinutes:             int(backend.GPUUsageWindow.Minutes()),
			UnderutilizedBelowPercent: underutilizedPercent,
			Workloads:                 make([]WorkloadGPUUtilization, 0, len(usage)),
		}
		var busyGPUs float64
		for _, u := range usage {
			if u.Unmeasured {
				out.Unmeasured = append(out.Unmeasured, UnmeasuredGPUs{
					Namespace: u.Namespace, Workload: u.Workload, Pool: u.Pool, GPUs: u.GPUs, JustStarted: u.JustStarted,
				})
				continue
			}
			idle := float64(u.GPUs) * (1 - u.AvgUtilPercent/100)
			out.AllocatedGPUs += u.GPUs
			out.IdleGPUEquivalents += idle
			busyGPUs += float64(u.GPUs) * u.AvgUtilPercent / 100
			out.Workloads = append(out.Workloads, WorkloadGPUUtilization{
				Namespace:            u.Namespace,
				Workload:             u.Workload,
				Pool:                 u.Pool,
				GPUs:                 u.GPUs,
				AvgUtilPercent:       round2(u.AvgUtilPercent),
				AvgMemoryUsedPercent: round2(u.AvgMemoryUsedPercent),
				IdleGPUEquivalents:   round2(idle),
				Underutilized:        u.AvgUtilPercent < underutilizedPercent,
			})
		}
		if out.AllocatedGPUs > 0 {
			out.AvgUtilPercent = round2(busyGPUs / float64(out.AllocatedGPUs) * 100)
		}
		out.IdleGPUEquivalents = round2(out.IdleGPUEquivalents)

		slices.SortFunc(out.Workloads, func(a, b WorkloadGPUUtilization) int {
			if c := cmp.Compare(b.IdleGPUEquivalents, a.IdleGPUEquivalents); c != 0 {
				return c
			}
			if c := cmp.Compare(a.Namespace, b.Namespace); c != 0 {
				return c
			}
			return cmp.Compare(a.Workload, b.Workload)
		})
		return nil, out, nil
	}
}

func filterNamespace(usage []backend.GPUUsage, namespace string) ([]backend.GPUUsage, error) {
	var out []backend.GPUUsage
	var names []string
	for _, u := range usage {
		if u.Namespace == namespace {
			out = append(out, u)
		}
		if !slices.Contains(names, u.Namespace) {
			names = append(names, u.Namespace)
		}
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("no gpu usage for namespace %q; namespaces with usage: %s", namespace, strings.Join(names, ", "))
	}
	return out, nil
}
