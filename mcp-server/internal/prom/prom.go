// Package prom is a small client for the Prometheus HTTP API. It sends
// instant queries only, which every Prometheus-compatible server answers,
// including Thanos, Mimir and the managed services of cloud providers.
package prom

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// requestTimeout bounds one query, so a stuck server fails the tool call
// instead of holding it open.
const requestTimeout = 15 * time.Second

// maxResponseBytes bounds how much of a response is read.
const maxResponseBytes = 32 << 20

// Config says where one cluster's metrics are.
type Config struct {
	// URL is the server's base URL, without /api/v1.
	URL string `json:"url"`
	// TokenFile holds a bearer token. It is read again for every query, so a
	// token that something else renews keeps working.
	TokenFile string `json:"tokenFile,omitempty"`
	// Labels are added to every selector. A server that holds several
	// clusters' metrics needs the label that tells them apart.
	Labels map[string]string `json:"labels,omitempty"`
}

var labelName = regexp.MustCompile(`^[a-zA-Z_][a-zA-Z0-9_]*$`)

// Validate reports settings that could not work or would leak a secret.
func (c Config) Validate() error {
	u, err := url.Parse(c.URL)
	if err != nil {
		// url.Parse errors repeat the URL, which may hold a password.
		return errors.New("prometheus url is not a valid URL")
	}
	if (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return errors.New("prometheus url must look like http://HOST:9090 or https://HOST")
	}
	if u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return errors.New("prometheus url must hold no user, password, query or fragment")
	}
	if c.TokenFile != "" && u.Scheme != "https" && !loopback(u.Hostname()) {
		return errors.New("prometheus tokenFile needs an https url, or the token would cross the network in clear text")
	}
	for name := range c.Labels {
		if !labelName.MatchString(name) || name == "__name__" {
			return fmt.Errorf("prometheus label %q is not a valid label name", name)
		}
	}
	return nil
}

func loopback(host string) bool {
	if host == "localhost" {
		return true
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

// Client queries one Prometheus server.
type Client struct {
	config Config
	http   *http.Client
}

// New returns a client for the server c describes.
func New(c Config) (*Client, error) {
	if err := c.Validate(); err != nil {
		return nil, err
	}
	return &Client{config: c, http: &http.Client{Timeout: requestTimeout}}, nil
}

// Selector returns a PromQL selector for metric with the configured labels,
// followed by extra matchers such as `pod!=""`.
func (c *Client) Selector(metric string, extra ...string) string {
	var matchers []string
	for _, name := range slices.Sorted(maps.Keys(c.config.Labels)) {
		matchers = append(matchers, name+"="+strconv.Quote(c.config.Labels[name]))
	}
	matchers = append(matchers, extra...)
	return metric + "{" + strings.Join(matchers, ",") + "}"
}

// Sample is one series of an instant query's result.
type Sample struct {
	Labels map[string]string
	Value  float64
}

// Query runs an instant query that returns a vector, evaluated now.
func (c *Client) Query(ctx context.Context, query string) ([]Sample, error) {
	endpoint := strings.TrimRight(c.config.URL, "/") + "/api/v1/query?" + url.Values{"query": {query}}.Encode()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, errors.New("query Prometheus: invalid request")
	}
	if c.config.TokenFile != "" {
		token, err := os.ReadFile(c.config.TokenFile)
		if err != nil {
			return nil, fmt.Errorf("read Prometheus token: %w", err)
		}
		req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(token)))
	}
	res, err := c.http.Do(req)
	if err != nil {
		// url.Error repeats the whole encoded query; the cause is enough.
		var urlErr *url.Error
		if errors.As(err, &urlErr) {
			err = urlErr.Err
		}
		return nil, fmt.Errorf("query Prometheus: %w", err)
	}
	defer res.Body.Close()
	body, err := io.ReadAll(io.LimitReader(res.Body, maxResponseBytes+1))
	if err != nil {
		return nil, fmt.Errorf("read Prometheus response: %w", err)
	}
	if len(body) > maxResponseBytes {
		return nil, fmt.Errorf("the Prometheus response is over %d MiB", maxResponseBytes>>20)
	}
	return parse(res.StatusCode, body)
}

// parse decodes a query response. Prometheus reports a failed query as JSON
// with a status code of 400 or more; a proxy in between may answer in HTML.
func parse(status int, body []byte) ([]Sample, error) {
	var r struct {
		Status string `json:"status"`
		Error  string `json:"error"`
		Data   struct {
			ResultType string `json:"resultType"`
			Result     []struct {
				Metric map[string]string `json:"metric"`
				// A Unix time and the value as a string.
				Value [2]any `json:"value"`
			} `json:"result"`
		} `json:"data"`
	}
	err := json.Unmarshal(body, &r)
	if err == nil && r.Status == "error" {
		return nil, fmt.Errorf("query Prometheus: %s", r.Error)
	}
	if status != http.StatusOK {
		return nil, fmt.Errorf("query Prometheus: HTTP %d %s", status, http.StatusText(status))
	}
	if err != nil || r.Status != "success" {
		return nil, errors.New("query Prometheus: the answer is not a Prometheus API response; check the url")
	}
	if r.Data.ResultType != "vector" {
		return nil, fmt.Errorf("query Prometheus: got a %s, want a vector", r.Data.ResultType)
	}
	samples := make([]Sample, 0, len(r.Data.Result))
	for _, s := range r.Data.Result {
		text, ok := s.Value[1].(string)
		if !ok {
			return nil, errors.New("query Prometheus: a sample has no value")
		}
		value, err := strconv.ParseFloat(text, 64)
		if err != nil {
			return nil, fmt.Errorf("query Prometheus: sample value %q is not a number", text)
		}
		samples = append(samples, Sample{Labels: s.Metric, Value: value})
	}
	return samples, nil
}
