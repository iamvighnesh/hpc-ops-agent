// Package opencost is a small client for OpenCost's allocation API, which
// splits a cluster's cost by namespace and day.
package opencost

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/backend"
	"github.com/iamvighnesh/hpc-ops-agent/mcp-server/internal/endpoint"
)

// requestTimeout bounds one request. OpenCost works allocations out on demand
// with many Prometheus queries per day, so a month of a large cluster is slow.
const requestTimeout = 2 * time.Minute

// Config says where one cluster's costs are.
type Config struct {
	// URL is OpenCost's API, port 9003 by default. The OpenCost UI is another port.
	URL string `json:"url"`
	// TokenFile holds a bearer token, for an API behind a proxy that asks for one.
	TokenFile string `json:"tokenFile,omitempty"`
	// Cluster picks one cluster, by its OpenCost cluster ID. Only an OpenCost
	// whose Prometheus holds several clusters needs it.
	Cluster string `json:"cluster,omitempty"`
}

// Validate reports settings that could not work or would leak a secret.
func (c Config) Validate() error {
	return c.endpoint().Validate("opencost")
}

func (c Config) endpoint() endpoint.Config {
	return endpoint.Config{URL: c.URL, TokenFile: c.TokenFile}
}

// Client reads one OpenCost server.
type Client struct {
	cluster string
	http    *endpoint.Client
}

// New returns a client for the server c describes.
func New(c Config) (*Client, error) {
	if err := c.Validate(); err != nil {
		return nil, err
	}
	return &Client{cluster: c.Cluster, http: endpoint.NewClient(c.endpoint(), requestTimeout)}, nil
}

// Allocations returns the cost of each namespace, and of idle capacity, for
// each whole UTC day in [from, to). Days without costs are left out.
func (c *Client) Allocations(ctx context.Context, from, to time.Time) ([]backend.CostAllocation, error) {
	query := url.Values{
		"window":      {from.UTC().Format(time.RFC3339) + "," + to.UTC().Format(time.RFC3339)},
		"step":        {"24h"},
		"aggregate":   {"cluster,namespace"},
		"includeIdle": {"true"},
	}
	if c.cluster != "" {
		query.Set("filter", "cluster:"+strconv.Quote(c.cluster))
	}
	status, body, err := c.http.Get(ctx, "/allocation", query)
	if err != nil {
		return nil, fmt.Errorf("query OpenCost: %w", err)
	}
	days, err := parse(status, body)
	if err != nil {
		return nil, err
	}

	var out []backend.CostAllocation
	var clusters []string
	for _, day := range days {
		for _, a := range day {
			cost := a.cost()
			// OpenCost can add an empty idle entry to a day before its first data.
			if cost == (backend.CostAllocation{Date: cost.Date, Namespace: cost.Namespace}) {
				continue
			}
			out = append(out, cost)
			if id := a.Properties.Cluster; id != "" && !slices.Contains(clusters, id) {
				clusters = append(clusters, id)
			}
		}
	}
	if len(clusters) > 1 {
		slices.Sort(clusters)
		return nil, fmt.Errorf("OpenCost holds the costs of several clusters (%s); set opencost.cluster to one of them", strings.Join(clusters, ", "))
	}
	if len(out) == 0 {
		return nil, errors.New("OpenCost has no costs for these days; it needs data from a whole UTC day, so a new installation has none until the next day")
	}
	return out, nil
}

// allocation is the part of an OpenCost allocation that is read. Each cost has
// an adjustment, which reconciles it with the cloud bill when that is set up.
type allocation struct {
	// Name is CLUSTER/NAMESPACE, or a name such as __idle__ alone.
	Name       string `json:"name"`
	Properties struct {
		Cluster string `json:"cluster"`
	} `json:"properties"`
	Window struct {
		Start time.Time `json:"start"`
	} `json:"window"`
	GPUCost                    amount `json:"gpuCost"`
	GPUCostAdjustment          amount `json:"gpuCostAdjustment"`
	CPUCost                    amount `json:"cpuCost"`
	CPUCostAdjustment          amount `json:"cpuCostAdjustment"`
	RAMCost                    amount `json:"ramCost"`
	RAMCostAdjustment          amount `json:"ramCostAdjustment"`
	PVCost                     amount `json:"pvCost"`
	PVCostAdjustment           amount `json:"pvCostAdjustment"`
	NetworkCost                amount `json:"networkCost"`
	NetworkCostAdjustment      amount `json:"networkCostAdjustment"`
	LoadBalancerCost           amount `json:"loadBalancerCost"`
	LoadBalancerCostAdjustment amount `json:"loadBalancerCostAdjustment"`
}

// cost converts a to the backend's type. Load balancers count as network.
func (a allocation) cost() backend.CostAllocation {
	return backend.CostAllocation{
		Date: a.Window.Start.UTC(),
		// Cluster IDs can hold slashes, as EKS ARNs do; namespaces cannot.
		Namespace:   a.Name[strings.LastIndex(a.Name, "/")+1:],
		GPUCost:     float64(a.GPUCost + a.GPUCostAdjustment),
		CPUCost:     float64(a.CPUCost + a.CPUCostAdjustment),
		RAMCost:     float64(a.RAMCost + a.RAMCostAdjustment),
		StorageCost: float64(a.PVCost + a.PVCostAdjustment),
		NetworkCost: float64(a.NetworkCost + a.NetworkCostAdjustment + a.LoadBalancerCost + a.LoadBalancerCostAdjustment),
	}
}

// amount is a cost in USD. OpenCost sends null for a cost it could not work
// out. Reading that as zero would understate the total, so it is an error.
type amount float64

var errNullCost = errors.New("OpenCost could not work out one of the costs; check its prices")

func (a *amount) UnmarshalJSON(data []byte) error {
	if string(data) == "null" {
		return errNullCost
	}
	return json.Unmarshal(data, (*float64)(a))
}

// parse decodes a response into one set of allocations per day. The error text
// that OpenCost sends with a server error is left out: it repeats whole
// Prometheus queries and internal addresses.
func parse(status int, body []byte) ([]map[string]allocation, error) {
	if status != http.StatusOK {
		return nil, fmt.Errorf("query OpenCost: HTTP %d %s; the OpenCost log says why", status, http.StatusText(status))
	}
	var r struct {
		Code int                     `json:"code"`
		Data []map[string]allocation `json:"data"`
	}
	err := json.Unmarshal(body, &r)
	if errors.Is(err, errNullCost) {
		return nil, errNullCost
	}
	if err != nil || r.Code != http.StatusOK {
		return nil, errors.New("query OpenCost: the answer is not an allocation API response; check that the url is the API's port, 9003 by default, not the UI's")
	}
	return r.Data, nil
}
