# Run records in PostgreSQL

The agent keeps run records in a JSON Lines file by default. With `HPC_OPS_DATABASE_URL` set, it keeps them in PostgreSQL instead, so that several API replicas share one history ([ADR 0004](adr/0004-run-storage.md)). The agent uses only core SQL and `jsonb`, so any supported PostgreSQL version works, wherever it runs: a managed service on any cloud, an operator on Kubernetes, or a container on a laptop. CI tests against PostgreSQL 18.

## What the agent needs

| Need | Detail |
|---|---|
| A database and a role that owns it | The role creates the `runs` and `schema_migrations` tables on first start. No superuser rights are needed. |
| A connection URI | `HPC_OPS_DATABASE_URL`, for example `postgresql://hpcops@db.example.com:5432/hpcops?sslmode=verify-full`. |
| TLS to any host that is not local | The agent refuses a remote host unless `sslmode` is `require`, `verify-ca` or `verify-full`. Prefer `verify-full`, with `sslrootcert` naming the server's CA file. |
| The password | In the URI, or in `PGPASSWORD`, which keeps it out of the URI. Other libpq variables, such as `PGSSLROOTCERT`, work too. |
| One user-id key for every replica | `HPC_OPS_USER_KEY_FILE`, a file mounted from a secret. See [The user-id key](#the-user-id-key). |

On start, the agent applies any numbered SQL files in `agent/src/hpc_ops/migrations/` that the database has not seen, in one transaction, under an advisory lock. Replicas that start together therefore apply each file once.

## Choosing where it runs

| Option | Use it for | Who looks after the database |
|---|---|---|
| Container on the laptop | Local development: `make dev DB=postgres` | Nobody. The data stays in a Docker volume. |
| CloudNativePG on kind | Trying the self-hosted path locally: `make dev DB=cnpg` | Nobody. The data stays in the kind cluster. |
| Managed PostgreSQL | Teams that want backups, patching and failover handled by a cloud provider | The provider, within the settings the team picks |
| CloudNativePG on Kubernetes | Teams that run their own clusters (any cloud, or on-premises) and want the database beside the agent | The team, through the operator |

## Local development

`make dev DB=postgres` starts the container `hpcops-dev-db` (`postgres:18`) on `127.0.0.1:5433`, with user, password and database all `hpcops`. Runs are kept in the Docker volume `hpcops-dev-db-data`. `docker rm -f hpcops-dev-db && docker volume rm hpcops-dev-db-data` removes both.

`make dev DB=cnpg` installs the CloudNativePG operator in the `hpc-ops` kind cluster, creates the one-instance cluster in [deploy/postgres/cluster.yaml](../deploy/postgres/cluster.yaml), and forwards it to `127.0.0.1:5434`. The generated password stays in the `hpcops-db-app` Secret, and the script passes it to the API in `PGPASSWORD`. `make down` deletes it along with the kind clusters.

Without `DB`, `make dev` keeps the JSONL file, as before.

## Managed PostgreSQL

The same steps apply on every provider. Only the console or CLI used for them differs.

1. Create a PostgreSQL server on a supported major version. Examples include Azure Database for PostgreSQL flexible server, Amazon RDS or Aurora PostgreSQL, Google Cloud SQL for PostgreSQL, and other hosted PostgreSQL services.
2. Keep it off the public internet. Use the provider's private networking, so that only the agent's network can reach port 5432.
3. Create a database and a role for the agent, and make the role the database's owner:

   ```sql
   CREATE ROLE hpcops LOGIN PASSWORD 'from-your-secret-store';
   CREATE DATABASE hpcops OWNER hpcops;
   ```

4. Download the provider's CA certificate and mount it where the agent runs.
5. Set the connection, with the password from the secret store:

   ```bash
   export HPC_OPS_DATABASE_URL='postgresql://hpcops@SERVER_HOST:5432/hpcops?sslmode=verify-full&sslrootcert=/etc/hpc-ops/db-ca.pem'
   export PGPASSWORD='from-your-secret-store'
   ```

6. Turn on the provider's automated backups and point-in-time restore, and choose a retention period that suits the team.

The agent uses password authentication. Some providers also offer short-lived tokens from their identity service (for example Microsoft Entra ID or AWS IAM). The agent does not fetch those tokens yet, so treat that as a possible later change.

## Self-hosted with CloudNativePG

[CloudNativePG](https://cloudnative-pg.io/) is an operator that runs PostgreSQL on any Kubernetes cluster: AKS, EKS, GKE, on-premises or kind. `deploy/cnpg.sh` installs version 1.31.0. For a shared cluster, start from [deploy/postgres/cluster.yaml](../deploy/postgres/cluster.yaml) and change:

1. `instances: 3`, so the operator can fail over to a replica.
2. `storage.size` and a `storageClass` that the cluster offers.
3. Backups to object storage, set up as the CloudNativePG documentation describes for the installed version.
4. Resource requests and limits for the PostgreSQL pods.

The operator creates two things the agent uses:

- The Service `hpcops-db-rw`, which always points at the primary. An agent in the same cluster connects to `hpcops-db-rw.hpc-ops-db.svc:5432`.
- The Secret `hpcops-db-app`, which holds the `hpcops` role's password. Mount its `password` key as `PGPASSWORD`.

CloudNativePG serves TLS with its own CA, so use `sslmode=require` or better. For `verify-full`, mount the operator's CA certificate and set `sslrootcert`. The CloudNativePG documentation names the Secret that holds it; check it for the installed version.

## The user-id key

With sign-in on, each run records an opaque `userId`: an HMAC of the person's issuer and subject. The key for that HMAC must be the same on every replica, or one person gets a different id on each one. By default each machine makes its own key in `runs/.user-key`. When the agent runs on more than one replica, create one key and mount it on all of them:

```bash
openssl rand -hex 32 > user-key
kubectl -n hpc-ops create secret generic hpc-ops-user-key --from-file=user-key
rm user-key
```

The Helm chart mounts it when `userKeySecret.name` names the Secret ([Install with sign-in](deployment.md#install-with-sign-in)). Without the chart, mount the Secret as a file and point the agent at it, for example `HPC_OPS_USER_KEY_FILE=/etc/hpc-ops/user-key`. The file may hold 32 raw bytes or 64 hex digits. When the variable is set, the agent never creates the file and refuses to start without it. A cloud secret store works the same way through its Secrets Store CSI driver provider, which mounts the secret as a file.

Keep the key secret, and keep it as long as the runs. Anyone with both the key and a person's issuer and subject can check which runs that person asked. Replacing the key gives everyone new ids, so older runs show "Another signed-in user".

## Moving runs between stores

```bash
HPC_OPS_DATABASE_URL=postgresql://... uv run hpc-ops runs import runs/runs.jsonl
uv run hpc-ops runs export --output runs-export.jsonl
```

Import the JSONL file once, before the first `serve` against PostgreSQL, so that runs keep their order. If `runs/.user-key` made the `userId` values in that file, mount the same key through `HPC_OPS_USER_KEY_FILE`, so the API keeps recognising older runs. Export writes JSON Lines in the format agent-evals grades.

[Run record](reference/run-record.md) covers the format, and exporting or erasing runs.
