// Package endpoint checks and calls the HTTP APIs that one cluster's settings
// point at, such as Prometheus and OpenCost.
package endpoint

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// maxResponseBytes bounds how much of a response is read.
const maxResponseBytes = 32 << 20

// Config is an API's address and optional bearer token.
type Config struct {
	// URL is the API's base URL. A path prefix is kept.
	URL string `json:"url"`
	// TokenFile holds a bearer token. It is read again for every request, so a
	// token that something else renews keeps working.
	TokenFile string `json:"tokenFile,omitempty"`
}

// Validate reports settings that could not work or would leak a secret. The
// errors start with setting, the API's key in the clusters file.
func (c Config) Validate(setting string) error {
	u, err := url.Parse(c.URL)
	if err != nil {
		// url.Parse errors repeat the URL, which may hold a password.
		return fmt.Errorf("%s url is not a valid URL", setting)
	}
	if (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return fmt.Errorf("%s url must look like http://HOST:PORT or https://HOST", setting)
	}
	if u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return fmt.Errorf("%s url must hold no user, password, query or fragment", setting)
	}
	if c.TokenFile != "" && u.Scheme != "https" && !loopback(u.Hostname()) {
		return fmt.Errorf("%s tokenFile needs an https url, or the token would cross the network in clear text", setting)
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

// Client sends GET requests to one API.
type Client struct {
	config Config
	http   *http.Client
}

// NewClient returns a client for c, which must be valid. The timeout bounds one
// request, so a stuck server fails the tool call instead of holding it open.
func NewClient(c Config, timeout time.Duration) *Client {
	return &Client{config: c, http: &http.Client{Timeout: timeout}}
}

// Get requests path, which starts with a slash, and returns the status code and
// the body. The errors leave out the URL, which can be long and is internal.
func (c *Client) Get(ctx context.Context, path string, query url.Values) (int, []byte, error) {
	address := strings.TrimRight(c.config.URL, "/") + path + "?" + query.Encode()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, address, nil)
	if err != nil {
		return 0, nil, errors.New("invalid request")
	}
	if c.config.TokenFile != "" {
		token, err := os.ReadFile(c.config.TokenFile)
		if err != nil {
			return 0, nil, fmt.Errorf("read token: %w", err)
		}
		req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(token)))
	}
	res, err := c.http.Do(req)
	if err != nil {
		var urlErr *url.Error
		if errors.As(err, &urlErr) {
			err = urlErr.Err
		}
		return 0, nil, err
	}
	defer res.Body.Close()
	body, err := io.ReadAll(io.LimitReader(res.Body, maxResponseBytes+1))
	if err != nil {
		return 0, nil, fmt.Errorf("read response: %w", err)
	}
	if len(body) > maxResponseBytes {
		return 0, nil, fmt.Errorf("the response is over %d MiB", maxResponseBytes>>20)
	}
	return res.StatusCode, body, nil
}
