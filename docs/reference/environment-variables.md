# Environment variables

The Helm chart sets these from its [values](chart-values.md). Outside the chart they are set in the shell that starts `hpc-ops`.

## Model

| Variable | Meaning |
| --- | --- |
| `ANTHROPIC_API_KEY` | The Anthropic API key. On a laptop, a login from `ant auth login` works instead |

## Agent and API

| Variable | Meaning |
| --- | --- |
| `HPC_OPS_MCP_SERVER` | Path of the MCP server binary. `--server` overrides it. The container image sets it |
| `HPC_OPS_WEB_DIR` | Folder of the built web UI, for `serve` to serve it too. `--web-dir` overrides it. The container image sets it |
| `HPC_OPS_DATABASE_URL` | PostgreSQL connection URI for [run records](../postgres-hosting.md). Without it, runs go to the file that `--record` names |
| `HPC_OPS_USER_KEY_FILE` | File with the [user-id key](../postgres-hosting.md#the-user-id-key) that every replica shares |
| `HPC_OPS_BUILD_COMMIT` | Commit that the image was built from. The Dockerfile sets it, and it ends up in the run record |

`PGPASSWORD`, `PGSSLROOTCERT` and the other libpq variables work too.

## Sign-in

[Sign-in](../sign-in.md#settings) explains each one.

| Variable | Required | Meaning |
| --- | --- | --- |
| `HPC_OPS_OIDC_ISSUER` | Yes | The provider's issuer URL |
| `HPC_OPS_OIDC_CLIENT_ID` | Yes | Client id of the web UI |
| `HPC_OPS_OIDC_AUDIENCE` | Yes | `aud` value that the API accepts |
| `HPC_OPS_OIDC_SCOPES` | No | Scopes to ask for on top of `openid profile` |
| `HPC_OPS_OIDC_REQUIRED_SCOPE` | No | Scope that every token must carry |
| `HPC_OPS_OIDC_SEND_AUDIENCE` | No | `true` sends the audience with the sign-in request |
| `HPC_OPS_OIDC_PROVIDER_NAME` | No | Name on the sign-in button |

"Required" means required for sign-in. With none of them set, sign-in is off.

## Clusters and tracing

| Variable | Meaning |
| --- | --- |
| `KUBECONFIG` | Kubeconfig for `kube` clusters that name none |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Turns [tracing](../tracing.md) on. `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` works too, and other `OTEL_*` variables reach both processes |

## Development

| Variable | Meaning |
| --- | --- |
| `HPC_OPS_API` | API address that the web UI's development server forwards to. `http://127.0.0.1:8000` by default |
| `HPC_OPS_TEST_DATABASE_URL` | Database that the PostgreSQL tests may empty |
