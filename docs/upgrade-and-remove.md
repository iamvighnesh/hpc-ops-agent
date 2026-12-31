# Upgrade and remove

## Upgrade

1. Read the section of the new version in the [changelog](../CHANGELOG.md). "Upgrading from" lists what has to change.
2. Run the install command again with the new version and the same values file:

   ```bash
   helm upgrade hpc-ops-agent oci://ghcr.io/iamvighnesh/charts/hpc-ops-agent \
     --version VERSION -n hpc-ops -f values.yaml
   ```

3. Wait for the new pod:

   ```bash
   kubectl -n hpc-ops rollout status deployment/hpc-ops-agent
   ```

A replaced pod gets `terminationGracePeriodSeconds` to finish running questions. Without `database.url`, the recorded runs go with the old pod. [Run record](reference/run-record.md) shows how to export runs and move them into PostgreSQL.

With a database, the new version applies any new migrations when it starts. Replicas that start together apply each one once.

## Change a setting

The same command with an edited values file changes a setting. A change under `clusters` restarts the pods. A changed Secret does not, so it needs a restart by hand:

```bash
kubectl -n hpc-ops rollout restart deployment/hpc-ops-agent
```

Token files for Prometheus and OpenCost are read again for every query, so a new token works without a restart once Kubernetes has updated the mounted file.

## Go back

```bash
helm -n hpc-ops history hpc-ops-agent
helm -n hpc-ops rollback hpc-ops-agent REVISION
```

A rollback does not undo database migrations. There has been only one so far, so no released version has needed an older table layout. A database backup before an upgrade is still the safe choice.

## Remove

```bash
helm -n hpc-ops uninstall hpc-ops-agent
```

Helm removes what the chart created: the Deployment, ConfigMap, Service, Ingress, service account and its ClusterRole. These stay, because the chart did not create them:

| What stays | How to remove it |
| --- | --- |
| The namespace and its Secrets | `kubectl delete namespace hpc-ops` deletes both, and everything else in that namespace |
| Runs in PostgreSQL | Drop the database, after an export if the runs are still needed |
| The spot eviction recorder | `kubectl delete -f deploy/spot-evictions/collector.yaml` |
| App registrations at the identity provider | Delete them in the provider's console |
