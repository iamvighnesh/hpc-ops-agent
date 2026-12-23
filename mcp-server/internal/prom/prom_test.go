package prom

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func TestValidate(t *testing.T) {
	tests := []struct {
		name    string
		config  Config
		wantErr string // empty means valid
	}{
		{name: "in-cluster http", config: Config{URL: "http://prometheus.monitoring.svc:9090"}},
		{name: "path prefix", config: Config{URL: "https://mimir.example.com/prometheus"}},
		{name: "token over https", config: Config{URL: "https://prometheus.example.com", TokenFile: "token"}},
		{name: "token to this machine", config: Config{URL: "http://127.0.0.1:9091", TokenFile: "token"}},
		{name: "token over http", config: Config{URL: "http://prometheus.example.com", TokenFile: "token"}, wantErr: "https"},
		{name: "empty", config: Config{}, wantErr: "must look like"},
		{name: "no scheme", config: Config{URL: "prometheus:9090"}, wantErr: "must look like"},
		{name: "password", config: Config{URL: "https://me:hunter2@prometheus.example.com"}, wantErr: "no user, password"},
		{name: "broken URL with a password", config: Config{URL: "https://me:hunter2@host:port"}, wantErr: "not a valid URL"},
		{name: "query", config: Config{URL: "https://prometheus.example.com?token=hunter2"}, wantErr: "query"},
		{name: "label name", config: Config{URL: "http://p:9090", Labels: map[string]string{`a="b",c`: "d"}}, wantErr: "label"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			err := tt.config.Validate()
			if tt.wantErr == "" {
				if err != nil {
					t.Fatalf("Validate() = %v, want no error", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tt.wantErr) {
				t.Fatalf("Validate() = %v, want an error with %q", err, tt.wantErr)
			}
			if strings.Contains(err.Error(), "hunter2") {
				t.Errorf("Validate() error repeats the password: %v", err)
			}
		})
	}
}

func TestSelectorQuotesConfiguredLabels(t *testing.T) {
	c, err := New(Config{URL: "http://p:9090", Labels: map[string]string{"region": "uk", "cluster": `a"b\c`}})
	if err != nil {
		t.Fatal(err)
	}
	want := `up{cluster="a\"b\\c",region="uk",pod!=""}`
	if got := c.Selector("up", `pod!=""`); got != want {
		t.Errorf("Selector() = %s, want %s", got, want)
	}
}

func TestQuerySendsTheCurrentTokenAndKeepsThePathPrefix(t *testing.T) {
	var gotPath, gotQuery, gotAuth string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotPath, gotQuery, gotAuth = r.URL.Path, r.URL.Query().Get("query"), r.Header.Get("Authorization")
		_, _ = w.Write([]byte(`{"status":"success","data":{"resultType":"vector","result":[{"metric":{"pod":"a"},"value":[1797800000.5,"0.92"]}]}}`))
	}))
	defer server.Close()
	token := filepath.Join(t.TempDir(), "token")
	c, err := New(Config{URL: server.URL + "/prometheus/", TokenFile: token})
	if err != nil {
		t.Fatal(err)
	}

	for _, secret := range []string{"first", "renewed"} {
		if err := os.WriteFile(token, []byte(secret+"\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		got, err := c.Query(context.Background(), `up{pod="a"}`)
		if err != nil {
			t.Fatal(err)
		}
		if want := []Sample{{Labels: map[string]string{"pod": "a"}, Value: 0.92}}; !reflect.DeepEqual(got, want) {
			t.Errorf("Query() = %+v, want %+v", got, want)
		}
		if gotAuth != "Bearer "+secret {
			t.Errorf("Authorization = %q, want the token %q", gotAuth, secret)
		}
	}
	if gotPath != "/prometheus/api/v1/query" || gotQuery != `up{pod="a"}` {
		t.Errorf("request = %s with query %s", gotPath, gotQuery)
	}
}

func TestQueryErrors(t *testing.T) {
	tests := []struct {
		name, body, want string
		status           int
	}{
		{name: "PromQL error", status: 400, body: `{"status":"error","errorType":"bad_data","error":"parse error"}`, want: "parse error"},
		{name: "proxy sign-in page", status: 200, body: "<html>Sign in</html>", want: "not a Prometheus API response"},
		{name: "forbidden", status: 403, body: "no", want: "HTTP 403 Forbidden"},
		{name: "not a vector", status: 200, body: `{"status":"success","data":{"resultType":"scalar","result":[]}}`, want: "want a vector"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				w.WriteHeader(tt.status)
				_, _ = w.Write([]byte(tt.body))
			}))
			defer server.Close()
			c, err := New(Config{URL: server.URL})
			if err != nil {
				t.Fatal(err)
			}
			if _, err := c.Query(context.Background(), "up"); err == nil || !strings.Contains(err.Error(), tt.want) {
				t.Errorf("Query() error = %v, want one with %q", err, tt.want)
			}
		})
	}
}

func TestQueryErrorLeavesTheQueryOut(t *testing.T) {
	server := httptest.NewServer(http.NotFoundHandler())
	server.Close() // nothing listens there now
	c, err := New(Config{URL: server.URL})
	if err != nil {
		t.Fatal(err)
	}
	_, err = c.Query(context.Background(), "some_metric")
	if err == nil || strings.Contains(err.Error(), "some_metric") {
		t.Errorf("Query() error = %v, want one without the query", err)
	}
}
